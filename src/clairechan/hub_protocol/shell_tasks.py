""" The background shell commands of a conversation as its machine tells them to the hub, and how far its running turn is.

A client names a conversation and a command by their ids, never a file:
the machine serves only those the transcript of that conversation ties to that command.
"""
# Imports
import asyncio
from pathlib import Path

import msgspec

from clairechan.claude_code import task_list
from clairechan.claude_code.shell_tasks import RUNNING, work_in
from clairechan.hub_protocol import to_runner

# Constants
OUTPUT_BYTES: int = 200_000
""" The most of a file of output sent at once, its end. """
SETTLE_S: float = 1.0
""" How long after a step its transcript is read: Claude Code writes a step there after its hook, and steps come in groups. """
WAITING_CHARS: int = 300
""" The most of a prompt told as waiting, which the hub only compares with those it shows. """


# Classes
class Planned(msgspec.Struct, frozen=True, omit_defaults=True):
	""" An entry of the list a session keeps of what it set out to do. """
	subject: str
	status: str
	""" One of `pending`, `in_progress` or `completed`. """
	doing: str = ""
	""" The subject as worded while the session is at it, empty when it gave none. """


class Live(msgspec.Struct, frozen=True, tag_field="kind", tag="live", omit_defaults=True):
	""" How far the running turn is: the `tokens` the model wrote since the last prompt, the background commands that run,
	the list its session keeps of what it set out to do, and the start of each prompt `waiting` for Claude Code to read it. """
	tokens: int
	tasks: int
	plan: list[Planned] = []
	waiting: list[str] = []


class Task(msgspec.Struct, frozen=True):
	""" A background command, its times in seconds since 1970, `ended` being 0 while it runs. """
	id: str
	command: str
	description: str
	started: float
	ended: float
	status: str
	""" One of `running`, `completed`, `failed`, `killed`, `stopped`, or `lost` when nothing told its end. """
	code: int | None
	""" Its exit code, when its end told one. """


class File(msgspec.Struct, frozen=True):
	""" A file a command's output goes to. """
	path: str
	text: str
	skipped: int
	""" The bytes of the file that precede `text`, left out. """


class Tasks(msgspec.Struct, frozen=True, tag_field="kind", tag="tasks"):
	""" The answer to the `tasks` request of the same `request`: the commands, and the output of the one it named. """
	request: str
	tasks: list[Task]
	files: list[File]


class Pulse:
	""" Says when to tell how far each conversation is, once for the steps that come together. Its event loop owns it. """

	def __init__(self) -> None:
		self.waiting: set[str] = set()

	async def due(self, conversation: str) -> bool:
		""" Called at each step: returns `SETTLE_S` later, and says whether it is for this call to tell. """
		if conversation in self.waiting:
			return False
		self.waiting.add(conversation)
		await asyncio.sleep(SETTLE_S)
		self.waiting.discard(conversation)
		return True


# Functions
def live(transcript: Path, since: float) -> Live:
	""" How far a turn is, `since` being as `Work.read` takes it. A new session has no transcript until its first turn runs. """
	plan = [Planned(subject=task.subject, status=task.status, doing=task.active_form) for task in task_list.read(transcript)]
	if not transcript.exists():
		return Live(tokens=0, tasks=0, plan=plan)
	work = work_in(transcript)
	tokens, tasks = work.read(since)
	waiting = [text[:WAITING_CHARS] for text, at in work.waiting if at >= since]
	return Live(tokens=tokens, tasks=sum(task.status == RUNNING for task in tasks), plan=plan, waiting=waiting)


def answer(asked: to_runner.Tasks, transcript: Path | None, since: float) -> Tasks:
	""" What the hub asked of the conversation this transcript keeps, nothing when it has none, as one of Codex. """
	tasks = work_in(transcript).read(since)[1] if transcript else []
	files = [end_of(path) for task in tasks if task.id == asked.task for path in task.files()]
	return Tasks(request=asked.request, tasks=msgspec.convert(tasks, list[Task], from_attributes=True), files=files)


def end_of(path: Path) -> File:
	with path.open("rb") as file:
		skipped = max(path.stat().st_size - OUTPUT_BYTES, 0)
		file.seek(skipped)
		return File(path=str(path), text=file.read(OUTPUT_BYTES).decode("utf-8", errors="replace"), skipped=skipped)

