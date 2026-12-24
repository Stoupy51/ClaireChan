""" The list a session keeps of what it set out to do: a file per task, in a folder of its account named after the session. """
# Imports
import contextlib
import json
from pathlib import Path

import msgspec


# Classes
class Task(msgspec.Struct, frozen=True, rename="camel"):
	""" A task of a session's list, as its file tells it. """
	id: str
	subject: str
	status: str
	""" One of `pending`, `in_progress` or `completed`. """
	active_form: str = ""
	""" The subject as worded while the session is at it, empty when it gave none. """


# Functions
def folder_of(transcript: Path) -> Path:
	""" Where Claude Code keeps the list of the session a transcript belongs to.

	>>> folder_of(Path("/login/projects/D--site/0a1b.jsonl")).as_posix()
	'/login/tasks/0a1b'
	"""
	return transcript.parents[2] / "tasks" / transcript.stem


def read(transcript: Path) -> list[Task]:
	""" The tasks of a transcript's session in the order it made them, none for a session that keeps no list. """
	tasks: list[Task] = []
	for file in folder_of(transcript).glob("*.json"):
		# Claude Code replaces a task's file as its session changes it
		with contextlib.suppress(OSError, msgspec.DecodeError):
			tasks.append(msgspec.json.decode(file.read_bytes(), type=Task))
	return sorted(tasks, key=lambda task: (len(task.id), task.id))


def broken_files(account: Path) -> str | None:
	""" What the app reads of the task an account's sessions wrote last that its file does not have, None when it has it all. """
	newest = max((account / "tasks").glob("*/*.json"), key=lambda file: file.stat().st_mtime, default=None)
	if newest is None:
		return None
	written: dict[str, object] = json.loads(newest.read_text(encoding="utf-8"))
	missing = [field.encode_name for field in msgspec.structs.fields(Task) if field.required and field.encode_name not in written]
	return f"a task has no {missing[0]}" if missing else None

