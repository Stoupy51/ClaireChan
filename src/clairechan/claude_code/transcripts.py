""" The transcripts Claude Code keeps of every session and of each agent it runs, as JSON lines under `PROJECTS`. """
# Imports
import json
import re
import shutil
from collections.abc import Iterable
from contextlib import suppress
from pathlib import Path

from stouputils.typing import JsonDict

from clairechan.claude_code import COMPACTED, NOTES_OPEN, PROJECTS, unwrap_pastes

# Constants
CONTEXT_KINDS: tuple[str, ...] = ("input_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
""" The usage fields adding up to what the model read on a turn. """
TAIL_BYTES: int = 1_000_000
""" How much of the end of a transcript is read first to find its last turn, four times more until it holds the turn's prompt. """
PROJECT_CHARS: int = 200
""" The longest name Claude Code gives a project folder whole: it cuts a longer one and adds a hash to it. """
FOLDER: re.Pattern[bytes] = re.compile(rb'"cwd":\s*"((?:[^"\\]|\\.)*)"')
""" The working folder an entry records, found in a transcript's raw lines without reading them as JSON. """
MCP_SERVER: re.Pattern[bytes] = re.compile(rb'"name":\s*"mcp__([A-Za-z0-9_-]+?)__')
""" The MCP server of a tool a session called, found the same way. """
COMPACT: re.Pattern[str] = re.compile(r"<command-name>/compact</command-name>(?:.*<command-args>(.*)</command-args>)?", re.DOTALL)
""" A `/compact` asked for, with what to keep of the conversation, which Claude Code writes once it is compacted. """


# Functions
def read_rows(transcript: Path) -> list[JsonDict]:
	""" The entries of a transcript, leaving out a line still being written. """
	rows: list[JsonDict] = []
	for line in transcript.read_text(encoding="utf-8").splitlines():
		with suppress(json.JSONDecodeError):
			rows.append(json.loads(line))
	return rows


def replies(rows: Iterable[JsonDict]) -> list[JsonDict]:
	""" The model's replies that report their usage, as the `message` of their last entry:
	a reply has one entry per block it holds, each repeating its usage. """
	messages = (row["message"] for row in rows if row["type"] == "assistant")
	return list({message["id"]: message for message in messages if "usage" in message}.values())


def last_turn(transcript: Path) -> list[JsonDict]:
	""" The entries of a transcript from the last prompt the user typed on.
	It is read from its end, as a long conversation's transcript holds hundreds of megabytes. """
	size, tail = transcript.stat().st_size, TAIL_BYTES
	while True:
		with transcript.open("rb") as file:
			file.seek(max(size - tail, 0))
			lines = file.read().decode("utf-8", errors="replace").splitlines()
		rows: list[JsonDict] = []
		# The first line read from within the file may start in the middle of an entry, and the last one be still written
		for line in lines[1 if tail < size else 0:]:
			with suppress(json.JSONDecodeError):
				rows.append(json.loads(line))
		if (prompts := [index for index, row in enumerate(rows) if is_prompt(row)]) or tail >= size:
			return rows[prompts[-1] if prompts else 0:]
		tail *= 4


def context_size(usage: JsonDict) -> int:
	""" What the model read on a turn, from the `usage` of its reply. """
	return sum(usage.get(kind, 0) for kind in CONTEXT_KINDS)


def context_tokens(transcript: Path) -> int:
	""" Size of a conversation at its last reply, 0 when it was compacted since. """
	for line in reversed(transcript.read_text(encoding="utf-8").splitlines()):
		entry = json.loads(line)
		if entry.get("subtype") == "compact_boundary":
			return 0
		if usage := entry.get("message", {}).get("usage"):
			return context_size(usage)
	return 0


def sessions(session_id: str, projects: Path | None = None) -> list[Path]:
	""" The transcripts of a session, one per project it ran in, under the `projects` folder of an account, `PROJECTS` by default. """
	return list((projects or PROJECTS).glob(f"*/{session_id}.jsonl"))


def exchanges(rows: Iterable[JsonDict]) -> list[tuple[str, str]]:
	""" The prompts the user typed and the reply that ended each turn, leaving out tool results, slash commands and agents.

	>>> rows = [
	... 	{"type": "user", "message": {"content": "Lance les tests."}},
	... 	{"type": "assistant", "message": {"content": [{"type": "text", "text": "Je lance."}, {"type": "tool_use"}]}},
	... 	{"type": "user", "message": {"content": [{"type": "tool_result", "content": "ok"}]}},
	... 	{"type": "assistant", "message": {"content": [{"type": "text", "text": "Ils passent."}]}},
	... 	{"type": "user", "message": {"content": "<command-name>/clear</command-name>"}},
	... ]
	>>> exchanges(rows)
	[('prompt', 'Lance les tests.'), ('reply', 'Ils passent.')]
	"""
	turns: list[tuple[str, str]] = []
	reply = ""
	for row in rows:
		if row.get("isSidechain") or row.get("isMeta"):
			continue
		if is_prompt(row):
			turns += [("reply", reply)] if reply else []
			turns.append(("prompt", " ".join(texts_of(row))))
			reply = ""
		elif row.get("type") == "assistant" and (texts := texts_of(row)):
			reply = texts[-1]
	return turns + ([("reply", reply)] if reply else [])


def is_prompt(row: JsonDict) -> bool:
	""" Whether the entry is a prompt the user typed, not a tool result, a slash command, an agent's or a compaction's summary. """
	if row.get("type") != "user" or row.get("isSidechain") or row.get("isMeta") or row.get("isCompactSummary"):
		return False
	texts = texts_of(row)
	return bool(texts) and not texts[0].startswith("<")


def texts_of(row: JsonDict) -> list[str]:
	""" The texts of an entry's message, minus its tool calls, results, thinking, the editor's context and the notes the app adds. """
	content = row.get("message", {}).get("content", "")
	texts = [content] if isinstance(content, str) else [block.get("text", "") for block in content if block.get("type") == "text"]
	return [unwrap_pastes(text).split(NOTES_OPEN)[0].strip() for text in texts if text.strip() and not text.startswith("<ide_")]


class Tail:
	""" A transcript read as it grows: each `read` gives only the entries written since the last one.
	Given its `session`, it follows the transcript Claude Code moves to another project folder when the session enters a worktree. """

	def __init__(self, transcript: Path, session: str = "") -> None:
		self.transcript, self.session = transcript, session
		self.offset = 0
		""" Where the next read starts, in bytes, after the last whole entry read. """
		self.lines = 0
		""" How many lines were read, which a moved transcript keeps at its start. """

	def follow(self) -> None:
		""" Finds the transcript again once it has moved, past the lines already read. """
		if self.transcript.exists() or not self.session or not (paths := sessions(self.session)):
			return
		self.transcript = paths[0]
		data = self.transcript.read_bytes()
		self.offset = 0
		for _ in range(self.lines):
			self.offset = data.find(b"\n", self.offset) + 1 or len(data)

	def read(self) -> list[JsonDict]:
		""" The entries written since the last read, leaving a line still being written for the next one. """
		self.follow()
		with self.transcript.open("rb") as file:
			file.seek(self.offset)
			data = file.read()
		rows: list[JsonDict] = []
		start = 0
		while start < len(data):
			end = data.find(b"\n", start)
			line = data[start:] if end < 0 else data[start:end]
			try:
				rows += [json.loads(line)] if line.strip() else []
			except json.JSONDecodeError:
				# A last line without its end is still being written, a broken one in the middle is skipped
				if end < 0:
					break
			start = len(data) if end < 0 else end + 1
		self.offset += start
		self.lines += data.count(b"\n", 0, start)
		return rows


class Progress:
	""" A session's work as it goes, turned from its transcript's entries into steps: the prompts the user typed,
	every text of the model (`said`), every tool it called (`tool`, with its `input`), and once a turn is over its last text (`reply`).
	Tool results, agents and slash commands but `/compact` are left out.

	>>> progress = Progress()
	>>> user = {"type": "user", "message": {"content": "Lance les tests."}}
	>>> said = {"type": "assistant", "message": {"content": [{"type": "text", "text": "Je lance."}, {"type": "tool_use"}]}}
	>>> [step["kind"] for step in progress.steps([user, said])]
	['prompt', 'said', 'tool']
	>>> queued = {"type": "queued_command", "prompt": "Et le lint.", "origin": {"kind": "human"}}
	>>> progress.steps([{"type": "attachment", "attachment": queued}])
	[{'kind': 'prompt', 'text': 'Et le lint.'}]
	>>> progress.end(), progress.end()
	([{'kind': 'reply', 'text': 'Je lance.'}], [])
	"""

	def __init__(self) -> None:
		self.last = ""
		""" The last text of the turn running, which becomes its reply once the turn is over. """

	def steps(self, rows: Iterable[JsonDict]) -> list[JsonDict]:
		""" The steps of new entries of the transcript, a prompt ending the turn before it unless that turn took it in. """
		found: list[JsonDict] = []
		for row in rows:
			# A message the user sends during a turn is an attachment of that turn, and not a `user` entry
			queued: JsonDict = row.get("attachment", {})
			if queued.get("type") == "queued_command" and queued.get("origin", {}).get("kind") == "human":
				told: JsonDict = {"type": "user", "message": {"content": queued["prompt"]}}
				found += [{"kind": "prompt", "text": " ".join(texts_of(told))}] if is_prompt(told) else []
			elif is_prompt(row):
				found += [*self.end(), {"kind": "prompt", "text": " ".join(texts_of(row))}]
			elif row.get("type") == "user" and (compact := COMPACT.match(" ".join(texts_of(row)))):
				found += [*self.end(), {"kind": "prompt", "text": f"/compact {compact[1] or ''}".strip()}]
				self.last = COMPACTED
			elif row.get("type") == "assistant" and not (row.get("isSidechain") or row.get("isMeta")):
				found += [step for block in row["message"]["content"] if (step := self.step(block))]
		return found

	def step(self, block: JsonDict) -> JsonDict | None:
		if block.get("type") == "tool_use":
			return {"kind": "tool", "tool": str(block.get("name", "")), "input": block.get("input") or {}, "use": block.get("id", "")}
		if block.get("type") == "text" and (text := str(block.get("text", "")).strip()):
			self.last = text
			return {"kind": "said", "text": text}
		return None

	def end(self) -> list[JsonDict]:
		""" The reply of the turn running, once it is over, nothing when it said nothing. """
		reply, self.last = self.last, ""
		return [{"kind": "reply", "text": reply}] if reply else []


def folder_of_session(rows: Iterable[JsonDict]) -> str:
	""" The folder a session worked in, as its entries record it. """
	return next((str(row["cwd"]) for row in rows if row.get("cwd")), "")


def carry(session_id: str, source: Path, target: Path) -> None:
	""" Copies a session's transcript, and its agents', from the `projects` folder of one account to another's,
	so that `--resume` finds it there, unless the target holds one written since: a conversation that comes back to an account
	it left takes there what it wrote on the other one. """
	for transcript in source.glob(f"*/{session_id}.jsonl"):
		folder = target / transcript.parent.name
		copy = folder / transcript.name
		if copy.exists() and copy.stat().st_mtime >= transcript.stat().st_mtime:
			continue
		folder.mkdir(parents=True, exist_ok=True)
		shutil.copy2(transcript, copy)
		if (agents := transcript.with_suffix("")).is_dir():
			shutil.copytree(agents, folder / agents.name, dirs_exist_ok=True)


def project_name(folder: str) -> str:
	r""" The folder of `PROJECTS` in which Claude Code keeps the sessions of a working folder.
	Every character but a letter or a digit becomes a dash.
	A name longer than Claude Code keeps whole is only cut, as `--resume` finds a session in any project folder.

	>>> project_name("C:\\Users\\me\\site"), project_name("/home/me/my site")
	('C--Users-me-site', '-home-me-my-site')
	>>> len(project_name("/a" * 300))
	200
	"""
	return re.sub(r"[^A-Za-z0-9]", "-", folder)[:PROJECT_CHARS]


def session_files(transcript: Path) -> list[tuple[str, Path]]:
	""" A session's files, by their path from its project folder: its transcript, then those of the folder named after it,
	its agents' transcripts and the tool results kept apart. """
	folder = transcript.with_suffix("")
	kept = sorted(path for path in folder.rglob("*") if path.is_file()) if folder.is_dir() else []
	return [(transcript.name, transcript), *((path.relative_to(transcript.parent).as_posix(), path) for path in kept)]


def place(session_id: str, copy: Path, projects: Path, folder: Path) -> Path:
	""" Puts a copy of a session's files, laid out as `session_files` names them, in the `projects` folder of an account,
	so that `--resume` finds it there, and returns its transcript: over the session where the account has it already,
	else in the project of the working `folder`. Any other transcript of the session there goes, as two make `--resume` find none. """
	found = sessions(session_id, projects)
	project = found[0].parent if found else projects / project_name(str(folder))
	for other in found[1:]:
		other.unlink()
		shutil.rmtree(other.with_suffix(""), ignore_errors=True)
	for path in sorted(copy.rglob("*")):
		if path.is_file():
			target = project / path.relative_to(copy)
			target.parent.mkdir(parents=True, exist_ok=True)
			shutil.copyfile(path, target)
	return project / f"{session_id}.jsonl"


def folders_in(data: bytes) -> set[str]:
	r""" The working folders the entries of a piece of a transcript record.

	>>> sorted(folders_in(b'{"cwd":"D:\\\\dev\\\\site","type":"user"}\n{"cwd": "/home/me"}\n'))
	['/home/me', 'D:\\dev\\site']
	"""
	return {json.loads(b'"' + found + b'"') for found in FOLDER.findall(data)}


def servers_in(data: bytes) -> set[str]:
	""" The MCP servers whose tools a piece of a transcript calls.

	>>> sorted(servers_in(b'{"name":"mcp__clairechan__weather"} {"name": "mcp__claude_ai_Gmail__send"} {"name":"Read"}'))
	['clairechan', 'claude_ai_Gmail']
	"""
	return {found.decode() for found in MCP_SERVER.findall(data)}


def agents_of(session_id: str) -> list[Path]:
	""" The transcripts of the agents a session started. """
	return [path for folder in PROJECTS.glob(f"*/{session_id}/subagents") for path in folder.glob("agent-*.jsonl")]


def agent_of(session_transcript: Path, agent_id: str) -> Path:
	""" Where an agent of the session keeps its transcript, which does not exist for Claude Code's own helpers. """
	return session_transcript.with_suffix("") / "subagents" / f"agent-{agent_id}.jsonl"


def agent_ids(session_transcript: Path) -> list[str]:
	return [path.stem.removeprefix("agent-") for path in (session_transcript.with_suffix("") / "subagents").glob("agent-*.jsonl")]


def read_meta(agent_transcript: Path) -> JsonDict:
	""" What an agent is, with its `description` and, when set, its `model`. """
	return json.loads(agent_transcript.with_suffix(".meta.json").read_text(encoding="utf-8"))


def broken_rows(rows: list[JsonDict]) -> str | None:
	""" What the app reads of a transcript that its entries do not have, None when they have it all. """
	if any(row.get("attachment", {}).get("type") == "queued_command" and "prompt" not in row["attachment"] for row in rows):
		return "a message sent during a turn has no prompt"
	assistant = [row for row in rows if row.get("type") == "assistant"]
	if not assistant:
		return None
	if any("message" not in row for row in assistant):
		return "an assistant entry has no message"
	if not (answers := replies(assistant)):
		return "no reply reports its usage"
	return next((f"usage has no {kind}" for answer in answers for kind in CONTEXT_KINDS if kind not in answer["usage"]), None)

