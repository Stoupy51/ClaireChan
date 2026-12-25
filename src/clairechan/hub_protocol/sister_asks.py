""" What the sister sessions of a machine ask the user: the permissions and the questions they wait on, and the answers they are given.

A sister session outlives the app and the runner, so its hook, this module run as a program, waits on files they read and write.
Claude Code's own dialog stays open meanwhile, and the first of the two to be answered wins.
A session started by hand has no hook: its dialog is read from its job, and answered with keys.
"""
# Imports
import os
import sys
import time
from contextlib import suppress
from pathlib import Path

import msgspec
import psutil
import stouputils as stp

from clairechan.claude_code import background, hooks
from clairechan.conversations.permission import QUESTION_TOOL, answered, refusal
from clairechan.hub_protocol import steps, to_hub
from clairechan.hub_protocol.events import asked_of
from clairechan.i18n import tr
from clairechan.paths import APP_DATA

# Constants
FOLDER: Path = APP_DATA / "sister_asks"
""" A file per request that waits, `<request>.json`, and its answer, `<request>.answer`, as the hook prints it to Claude Code.
The id of a request is when it was asked, then its hook's process. """
POLL_S: float = 0.5
WAIT_S: int = 2_000_000
""" How long Claude Code lets the hook wait, 23 days, about the longest its timers hold. Its dialog then asks alone. """
REFUSED: str = "The user refused it."


# Classes
class Asks:
	""" What a sister session asks, from one poll to the next. """

	def __init__(self, child_id: str, config: Path | None) -> None:
		self.child_id, self.config = child_id, config
		self.settled: set[str] = set()
		""" The requests found at the last poll that the session did not seem to wait on. """
		self.shown: to_hub.Asked | None = None
		""" The dialog without a hook the session waited in at the last poll. """

	def read(self, row: background.Row) -> list[to_hub.Asked] | None:
		""" The requests that wait now, None when that is not known yet. One poll may fall between two dialogs, or before
		a hook wrote its request: one answered in the terminal is dropped, and a dialog without a hook told, at the second. """
		if not row.session_id:
			return None
		found = hooked(row.session_id)
		# The session waits on one call of its own at a time, and works on while one of its agents waits
		own = [request for request, event in found.items() if not event.agent_id]
		settled = set(own[:-1] if row.status == "waiting" else own if row.status == "busy" else found)
		for request in settled & self.settled if row.status in ("waiting", "busy") else settled:
			drop(request)
			del found[request]
		self.settled = settled

		before, self.shown = self.shown, None
		if row.status == "waiting" and not found:
			self.shown = asked_in(row, background.dialog(self.child_id, self.config))
			return [self.shown] if self.shown == before else None
		return [asked_of(request, event.tool_name, event.tool_input) for request, event in found.items()]


# Functions
def main() -> None:
	""" The hook: leaves the request Claude Code gives in the folder it is told, and prints the answer. """
	event = hooks.decode(sys.stdin.buffer.read())
	asked = Path(sys.argv[1]) / f"{time.time_ns()}-{os.getpid()}.json"
	answer = asked.with_suffix(".answer")
	asked.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
	with stp.super_open(asked, "wb") as file:
		file.write(msgspec.json.encode(event))

	while asked.exists() and not answer.exists():
		time.sleep(POLL_S)
	if answer.exists():
		sys.stdout.buffer.write(answer.read_bytes())
	asked.unlink(missing_ok=True)
	answer.unlink(missing_ok=True)


def settings() -> dict[str, object]:
	""" The settings that give a sister session the hook. `-I` keeps the modules of the folder it works in out of it. """
	python = Path(sys.executable).with_name("python.exe" if sys.platform == "win32" else "python")
	hook = {"type": "command", "command": str(python), "args": ["-I", "-m", __name__, str(FOLDER)], "timeout": WAIT_S}
	return {"hooks": {hooks.PERMISSION_REQUEST: [{"hooks": [hook]}]}}


def hooked(session: str) -> dict[str, hooks.PermissionRequest]:
	""" The requests whose hook waits for the session, by their id, oldest first. """
	found: dict[str, hooks.PermissionRequest] = {}
	for file in sorted(FOLDER.glob("*.json")):
		# A hook stopped with its session leaves its request behind
		if not psutil.pid_exists(int(file.stem.rpartition("-")[2])):
			drop(file.stem)
			continue
		# Its hook takes it away once answered
		with suppress(FileNotFoundError, PermissionError):
			event = msgspec.json.decode(file.read_bytes(), type=hooks.PermissionRequest)
			if event.session_id == session:
				found[file.stem] = event
	return found


def settle(session: str, request: str, *, allowed: bool, answers: dict[str, str] | None) -> bool:
	""" Gives the hook that waits on the request the user's answer, and says whether one does. The first answer stands. """
	if not (event := hooked(session).get(request)):
		return False
	answer = FOLDER / f"{request}.answer"
	if not answer.exists():
		tool_input = answered(event.tool_input, answers) if answers else event.tool_input
		reason = refusal(event.tool_input, REFUSED)
		with stp.super_open(answer, "wb") as file:
			file.write(hooks.permission_decision(allowed=allowed, reason=reason, tool_input=tool_input))
	return True


def drop(request: str) -> None:
	""" Forgets a request answered elsewhere, whose hook then ends without a word. """
	(FOLDER / f"{request}.json").unlink(missing_ok=True)


def asked_in(row: background.Row, dialog: background.Dialog) -> to_hub.Asked:
	""" The request a session waits on in its terminal alone, whose id is that of no other dialog of the session.

	>>> row = background.Row("working", status="waiting", since=5)
	>>> asked = asked_in(row, background.Dialog("approve Bash: git push"))
	>>> asked.tool, asked.input, asked.request == asked_in(row, background.Dialog("approve Bash: git pull")).request
	('Bash', {'command': 'git push'}, False)
	>>> question = {"question": "Which one?", "options": [{"label": "Red", "description": "Warm"}]}
	>>> asked_in(row, background.Dialog("answer: Which one? (Red)", {"questions": [question]})).tool
	'AskUserQuestion'
	"""
	[request] = steps.digests([{"needs": dialog.needs, "since": row.since}])
	if dialog.block.get("questions"):
		return asked_of(request, QUESTION_TOOL, dialog.block)
	tool, _, call = dialog.needs.removeprefix("approve ").partition(": ")
	return asked_of(request, tool, {"command" if tool in ("Bash", "PowerShell") else "request": call})


def in_words(tool: str, *, allowed: bool, answers: dict[str, str] | None) -> str:
	""" The user's answer as the message a session takes once its dialog is refused, empty for a call it allows. """
	if answers:
		return "\n".join([tr("My answers:", "Mes réponses :"), *(f"- {question} {label}" for question, label in answers.items())])
	if allowed:
		return ""
	if tool == QUESTION_TOOL:
		return tr(
			"I would rather talk these questions over: ask me what you need to know first.",
			"Je préfère discuter de ces questions : demande-moi d'abord ce qu'il te faut savoir.",
		)
	return tr("I refused this call: go on without it.", "J'ai refusé cet appel : continue sans lui.")


if __name__ == "__main__":
	main()

