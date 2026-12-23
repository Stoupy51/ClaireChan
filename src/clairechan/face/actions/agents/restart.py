""" The process of a sister session: its priority, and its restart with another context window. """
# Imports
import threading
from pathlib import Path
from typing import TYPE_CHECKING

import psutil

from clairechan.claude_code import background, environment, run
from clairechan.face.actions.agents.listing import listed
from clairechan.i18n import tr

if TYPE_CHECKING:
	from clairechan.face.actions.agents.children import Children


# Functions
def resize(children: Children, child_id: str, tokens: int) -> None:
	""" Has the child compact at `tokens` from now on, on a thread of its own. """
	threading.Thread(target=restart, args=(children, child_id, tokens), daemon=True).start()


def restart(children: Children, child_id: str, tokens: int) -> None:
	""" Restarts the child on its conversation with the window, which a running one never takes, and has it go on. """
	child = listed(ended=True).get(child_id)
	# A restart would drop the permission request it waits on
	if not child or child.waiting:
		children.refused.emit(child_id, tr(
			"The context window of the sister session did not change: it waits for a permission, or it is gone.",
			"La fenêtre de contexte de la session sœur n'a pas changé : elle attend une permission, ou elle n'existe plus.",
		))
		return

	env = environment(child.config)
	# Held until the child works again, so that no watch reads it as ended meanwhile
	with children.restarting:
		background.set_compact_window(child_id, env, tokens)
		if run("respawn", child_id, env=env).returncode:
			children.refused.emit(child_id, tr("The sister session did not restart.", "La session sœur n'a pas redémarré."))
			return
		lower_priority(child_id)
		if child.awake:
			children.deliver(child_id, tr(
				"You were restarted to change your context window: go on with what you were doing.",
				"Tu as été relancée pour changer ta fenêtre de contexte : reprends ce que tu faisais.",
			))


def lower_priority(child_id: str) -> None:
	""" Puts the child's `claude` at idle priority, which the daemon that started it left at normal, and so what it runs. """
	for process in psutil.process_iter(["cmdline"]):
		cmdline: list[str] = process.info["cmdline"] or []
		# A child started again on its conversation resumes it by its id or by the path of its transcript
		sessions = [cmdline[at + 1] for at, argument in enumerate(cmdline[:-1]) if argument in ("--session-id", "--resume")]
		if any(Path(session).stem.startswith(child_id) for session in sessions):
			process.nice(psutil.IDLE_PRIORITY_CLASS)

