""" What the hub asks of a sister session, which her face does on a thread of its own, and the priority of its process. """
# Imports
import threading
from contextlib import suppress
from pathlib import Path
from typing import TYPE_CHECKING, assert_never

import psutil

from clairechan.claude_code import Choice
from clairechan.conversations import accounts
from clairechan.hub_protocol import sister_jobs, sisters
from clairechan.link import to_core, to_face

if TYPE_CHECKING:
	from clairechan.face.actions.agents.children import Children

# Constants
type Asked = (
	to_face.TellChild | to_face.PressChild | to_face.AnswerChild | to_face.ReleaseChild | to_face.RestartChild | to_face.MakeChild
)


# Functions
def later(children: Children, message: Asked) -> None:
	threading.Thread(target=do, args=(children, message), daemon=True).start()


def do(children: Children, message: Asked) -> None:
	""" Does what the hub asks of a sister session, and has the hub told why when it could not. """
	pool = accounts.Pool.load(accounts.FILE)
	try:
		match message:
			case to_face.TellChild(id=child_id, text=text):
				child = sister_jobs.tell(child_id, text, pool)
				# Attaching starts again a child that has no process, at normal priority
				lower_priority(child_id)
				children.follow(child_id, child.name, config=child.config, quiet=True)
			case to_face.PressChild(id=child_id, key=key):
				sister_jobs.press(child_id, key, pool)
			case to_face.AnswerChild(id=child_id, request=request, allowed=allowed, answers=answers):
				sister_jobs.answer(child_id, request, pool, allowed=allowed, answers=answers)
			case to_face.ReleaseChild(id=child_id):
				sister_jobs.release(child_id, pool)
				children.changed.emit(to_core.Child(id=child_id, name="", state="released"))
			case to_face.RestartChild(id=child_id, model=model, effort=effort, window=window, account=account):
				choice = Choice.offered(model, effort, autocompact=window)
				if account:
					lower_priority(move(children, child_id, account, choice, pool))
				elif choice != Choice():
					sister_jobs.restart(child_id, choice, pool)
					lower_priority(child_id)
			case to_face.MakeChild(conversation=conversation, text=text):
				options = children.options(conversation.autocompact, conversation.cwd)
				child_id = sister_jobs.start(conversation, pool, options)
				if text:
					child = sister_jobs.tell(child_id, text, pool)
					children.follow(child_id, child.name, config=child.config, quiet=True)
				lower_priority(child_id)
				# Told at rest: it is followed once it works
				children.changed.emit(to_core.Child(
					id=child_id, name=conversation.title, state=sisters.MADE_STATE, session=conversation.session, cwd=conversation.cwd,
				))
			case _:
				assert_never(message)
	except sister_jobs.RefusedError as why:
		conversation = message.conversation.id if isinstance(message, to_face.MakeChild) else sisters.conversation_of(message.id)
		children.refused.emit(conversation, str(why))


def move(children: Children, child_id: str, account: str, choice: Choice, pool: accounts.Pool) -> str:
	""" Has a sister session go on with another Claude account, watched there in place of where it ran, and gives its id there. """
	with sister_jobs.CHANGING:
		moved, child = sister_jobs.move(child_id, account, pool, choice)
		if moved == child_id:
			return moved
		children.unfollow(child_id)

	if child.awake:
		children.follow(moved, child.name, config=pool.find(account).config, quiet=True)
	else:
		# Nothing watches one at rest: the hub learns its account from this
		children.changed.emit(to_core.Child(id=moved, name=child.name, state="done", session=sisters.made()[moved].session))
	return moved


def lower_priority(child_id: str) -> None:
	""" Puts the child's `claude` at idle priority, which the daemon that started it left at normal, and so what it runs. """
	for process in psutil.process_iter(["cmdline"]):
		cmdline: list[str] = process.info["cmdline"] or []
		# A child started again on its conversation resumes it by its id or by the path of its transcript
		sessions = [cmdline[at + 1] for at, argument in enumerate(cmdline[:-1]) if argument in ("--session-id", "--resume")]
		if any(Path(session).stem.startswith(child_id) for session in sessions):
			# One that ended meanwhile must not keep the child it belonged to from being watched
			with suppress(psutil.NoSuchProcess):
				process.nice(psutil.IDLE_PRIORITY_CLASS)

