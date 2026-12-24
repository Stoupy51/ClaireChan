""" The process of a sister session: its priority, its restart with another model, effort or context window, and its end. """
# Imports
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import psutil

from clairechan.claude_code import Choice, background, environment, run
from clairechan.face.actions.agents.listing import listed
from clairechan.i18n import tr
from clairechan.link import to_core

if TYPE_CHECKING:
	from clairechan.face.actions.agents.children import Children


# Functions
def restart_later(children: Children, child_id: str, choice: Choice) -> None:
	""" Has the child run with the choice from now on, on a thread of its own. """
	threading.Thread(target=restart, args=(children, child_id, choice), daemon=True).start()


def restart(children: Children, child_id: str, choice: Choice) -> None:
	""" Restarts the child on its conversation with the choice, which a running one never takes, and has it go on. """
	# Held until the child works again, so that no watch reads it as ended meanwhile
	with children.restarting:
		child = listed(ended=True).get(child_id)
		# A restart would drop the permission request it waits on
		if not child or child.waiting:
			children.refused.emit(child_id, tr(
				"The sister session did not take its new settings: it waits for a permission, or it is gone.",
				"La session sœur n'a pas pris ses nouveaux réglages : elle attend une permission, ou elle n'existe plus.",
			))
			return

		env = environment(child.config)
		background.change_flags(child_id, env, choice)
		if run("respawn", child_id, env=env).returncode:
			children.refused.emit(child_id, tr("The sister session did not restart.", "La session sœur n'a pas redémarré."))
			return
		lower_priority(child_id)
		if child.awake:
			children.deliver(child_id, tr(
				"You were restarted to change your settings: go on with what you were doing.",
				"Tu as été relancée pour changer tes réglages : reprends ce que tu faisais.",
			))


def release_later(children: Children, child_id: str) -> None:
	""" Ends the child's process on a thread of its own, for the core to resume its session as one of her conversations. """
	threading.Thread(target=release, args=(children, child_id), daemon=True).start()


def release(children: Children, child_id: str) -> None:
	with children.restarting:
		child = listed().get(child_id)
		if child and (child.awake or child.shell):
			children.refused.emit(child_id, tr(
				"The sister session did not become a conversation: it still works, or a command it left in the background runs.",
				"La session sœur n'est pas devenue une conversation : elle travaille encore, ou une commande en arrière-plan tourne.",
			))
		elif child and run("stop", child_id, env=environment(child.config)).returncode:
			children.refused.emit(child_id, tr("The sister session did not stop.", "La session sœur ne s'est pas arrêtée."))
		else:
			children.changed.emit(to_core.Child(id=child_id, name="", state="released"))


def lower_priority(child_id: str) -> None:
	""" Puts the child's `claude` at idle priority, which the daemon that started it left at normal, and so what it runs. """
	for process in psutil.process_iter(["cmdline"]):
		cmdline: list[str] = process.info["cmdline"] or []
		# A child started again on its conversation resumes it by its id or by the path of its transcript
		sessions = [cmdline[at + 1] for at, argument in enumerate(cmdline[:-1]) if argument in ("--session-id", "--resume")]
		if any(Path(session).stem.startswith(child_id) for session in sessions):
			process.nice(psutil.IDLE_PRIORITY_CLASS)

