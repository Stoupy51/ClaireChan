""" What a transcript tells of a session at work: the shell commands it runs in the background, each with the files its output
goes to, the tokens the model wrote since the last prompt, and the prompts it has not read yet. """
# Imports
import functools
import os
import re
import shlex
import tempfile
import threading
from contextlib import suppress
from dataclasses import dataclass, replace
from datetime import datetime
from itertools import pairwise
from pathlib import Path

import msgspec

from clairechan.claude_code import NOTES_OPEN, unwrap_pastes

# Constants
SHELLS: tuple[str, ...] = ("Bash", "PowerShell")
""" The tools whose commands may run in the background. """
RUNNING: str = "running"
LOST: str = "lost"
""" The status of a command whose end the transcript never told, as the Claude Code that ran it stopped first. """
NOTICE: re.Pattern[str] = re.compile(
	r"<task-id>(?P<id>\w+)</task-id>.*?<status>(?P<status>\w+)</status>"
	r"(?:\s*<summary>.*?(?:exit code (?P<code>\d+)\)?)?</summary>)?",
	re.DOTALL,
)
""" The end of a background command, as Claude Code tells it to the model. """
HEREDOC: re.Pattern[str] = re.compile(r"<<-?\s*(['\"]?)(\w+)\1(.*)\n[\s\S]*?\n\s*\2\b")
""" A here-document, whose third group is what follows its mark on the command's line. """
REDIRECTIONS: frozenset[str] = frozenset({">", ">>", ">|", "&>", "&>>"})


# Classes
class Block(msgspec.Struct, frozen=True):
	""" A block of a message, as far as a tool call and its result are read from it. """
	id: str = ""
	name: str = ""
	input: dict[str, object] = {}
	tool_use_id: str = ""
	text: str = ""


class Usage(msgspec.Struct, frozen=True):
	output_tokens: int = 0


class Message(msgspec.Struct, frozen=True):
	id: str = ""
	content: list[Block] | str = ""
	usage: Usage | None = None


class Attachment(msgspec.Struct, frozen=True):
	type: str = ""


class Origin(msgspec.Struct, frozen=True):
	""" Who wrote a prompt: `human`, `peer` for another session, or Claude Code itself. """
	kind: str = "human"


class Launch(msgspec.Struct, frozen=True, rename={"task": "backgroundTaskId", "output": "backgroundOutputPath"}):
	""" What a tool returned, with the background command it left running, if any. """
	task: str = ""
	output: str = ""


class Row(msgspec.Struct, frozen=True, rename={
	"sidechain": "isSidechain", "meta": "isMeta", "summary": "isCompactSummary", "result": "toolUseResult",
}):
	""" A line of a transcript. """
	type: str = ""
	timestamp: datetime | None = None
	cwd: str = ""
	operation: str = ""
	content: object = None
	message: Message | None = None
	attachment: Attachment | None = None
	result: Launch | list[object] | str | None = None
	origin: Origin | None = None
	sidechain: bool = False
	meta: bool = False
	summary: bool = False


@dataclass(frozen=True)
class ShellTask:
	""" A command that runs in the background, or did: its times in seconds since 1970, `ended` being 0 while it runs. """
	id: str
	tool: str
	command: str
	description: str
	folder: Path
	output: str
	""" The file Claude Code writes its output to, empty when the transcript does not tell it. """
	started: float
	ended: float = 0.0
	status: str = RUNNING
	""" `RUNNING`, `LOST`, or the end Claude Code told: completed, failed, killed or stopped. """
	code: int | None = None
	""" Its exit code, when its end told one. """

	def files(self) -> list[Path]:
		""" The files that hold its output: the one Claude Code writes, then those the command redirects to. """
		own = [Path(self.output)] if self.output else []
		return [path for path in dict.fromkeys(own + redirected(self.command, self.folder, self.tool)) if path.is_file()]


class Work:
	""" What a session does, read in its transcript as it grows. Several threads may read it, as it keeps its own lock. """

	def __init__(self, transcript: Path) -> None:
		self.transcript = transcript
		self.lock = threading.Lock()
		self.offset = 0
		""" Where the next read starts, after the last whole line read. """
		self.calls: dict[str, Block] = {}
		""" The shell commands called since the last prompt, by the id their result carries. """
		self.written: dict[str, int] = {}
		""" The tokens of each message of the model since the last prompt: every line of a message repeats its usage. """
		self.tasks: dict[str, ShellTask] = {}
		self.waiting: list[tuple[str, float]] = []
		""" The prompts Claude Code keeps until the turn's next step or its end, with when each came. """

	def read(self, since: float) -> tuple[int, list[ShellTask]]:
		""" The tokens the model wrote since the last prompt, and the background commands of the whole session.

		Args:
			since: When the Claude Code that holds the session started, in seconds since 1970, `math.inf` when none does:
				a command older than it that never told its end is `LOST`.
		"""
		with self.lock:
			with self.transcript.open("rb") as file:
				file.seek(self.offset)
				for line in file:
					if not line.endswith(b"\n"):
						break
					self.offset += len(line)
					# Most of a transcript is tool results, which only a background command makes worth decoding
					if b'"tool_result"' not in line or b'"backgroundTaskId"' in line:
						with suppress(msgspec.DecodeError):
							self.follow(DECODER.decode(line))
			tasks = [
				replace(task, status=LOST) if task.status == RUNNING and task.started < since else task for task in self.tasks.values()
			]
			return sum(self.written.values()), tasks

	def follow(self, row: Row) -> None:
		at = row.timestamp.timestamp() if row.timestamp else 0.0
		match row:
			case Row(sidechain=True) | Row(meta=True):
				return
			case Row(type="assistant", message=Message(id=message, content=list(blocks), usage=Usage(output_tokens=tokens))):
				self.written[message] = tokens
				self.calls |= {block.id: block for block in blocks if block.name in SHELLS}
			case Row(type="user", result=Launch(task=task, output=output), message=Message(content=[Block(tool_use_id=use), *_])):
				if task and (call := self.calls.get(use)):
					command, description = (str(call.input.get(key) or "") for key in ("command", "description"))
					self.tasks[task] = ShellTask(task, call.name, command, description, Path(row.cwd), output, at)
			case Row(type="queue-operation", operation="enqueue", content=str(text)):
				self.end(text, at)
				self.waiting += [(prompt, at)] if (prompt := typed(text)) else []
			case Row(type="queue-operation", content=str(text)):
				self.end(text, at)
				self.taken(typed(text))
			case Row(type="user", result=None):
				self.calls, self.written = {}, {}
				self.taken(prompt_of(row))
			case Row(attachment=Attachment(type="queued_command")):
				self.calls, self.written = {}, {}
			case _:
				pass

	def taken(self, prompt: str) -> None:
		""" Drops the prompts read with this one, none when it is empty.
		Those before it were read too, or lost with the Claude Code that kept them. """
		if not prompt:
			return
		last = max((index for index, (text, _) in enumerate(self.waiting) if text in prompt), default=len(self.waiting))
		self.waiting = self.waiting[last + 1:]

	def end(self, notices: str, at: float) -> None:
		for notice in NOTICE.finditer(notices):
			if (task := self.tasks.get(notice["id"])) and not task.ended:
				code = int(notice["code"]) if notice["code"] else None
				self.tasks[task.id] = replace(task, ended=at, status=notice["status"], code=code)


# Constants
DECODER: msgspec.json.Decoder[Row] = msgspec.json.Decoder(Row)


# Functions
@functools.lru_cache(maxsize=32)
def work_in(transcript: Path) -> Work:
	""" The work told by a transcript, one for all its readers so that each reads only what was written since. """
	return Work(transcript)


def prompt_of(row: Row) -> str:
	""" The prompt of the user a `user` entry holds, empty for a compaction's summary and for another session's message. """
	if not row.message or row.summary or (row.origin and row.origin.kind != "human"):
		return ""
	content = row.message.content
	return typed(content if isinstance(content, str) else " ".join(block.text for block in content))


def typed(text: str) -> str:
	""" A prompt as the user wrote it, empty for a slash command and for what Claude Code or another session wrote.

	>>> typed("<task-notification>Done</task-notification>"), typed("/compact"), typed(f"Go on{NOTES_OPEN}Tests ended)")
	('', '', 'Go on')
	"""
	text = unwrap_pastes(text).split(NOTES_OPEN)[0].strip()
	return "" if text.startswith(("<", "/")) else text


def redirected(command: str, folder: Path, tool: str) -> list[Path]:
	""" The files a shell command redirects its output to, in their order, those a variable of the shell names left unresolved.

	>>> names = lambda command: [path.as_posix() for path in redirected(command, Path("site"), "Bash")]
	>>> names("uv run pytest > 'test log.txt' 2>&1; echo done >> end.txt"), names("make 2>&1 | tail -5")
	(['site/test log.txt', 'site/end.txt'], [])
	>>> names("cd web && cat > a.py <<'EOF'\\nprint(1 > 2)\\nEOF\\nnpm test &> out.log")
	['site/web/a.py', 'site/web/out.log']
	"""
	lexer = shlex.shlex(HEREDOC.sub(r"\3", command), posix=True, punctuation_chars=True)
	lexer.whitespace_split, lexer.commenters = True, ""
	if tool == "PowerShell":
		lexer.escape = ""
	files: list[Path] = []
	# A quote the command leaves open ends what can be told of it
	with suppress(ValueError):
		for word, target in pairwise(lexer):
			if word == "cd":
				folder = located(target, folder)
			elif word in REDIRECTIONS:
				files.append(located(target, folder))
	return files


def located(path: str, folder: Path) -> Path:
	""" Where a path of a command lies, given the folder the command works in: Git Bash writes `C:\\` as `/c/`. """
	path = os.path.expanduser(os.path.expandvars(path))
	if os.name == "nt":
		path = re.sub(r"^/tmp(?=/)", lambda _: tempfile.gettempdir(), path)
		path = re.sub(r"^/([A-Za-z])(?=/|$)", r"\1:/", path)
	return folder / path

