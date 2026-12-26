""" What the dream reads of the sessions' transcripts: the digest of each, cut into the files a reader agent takes. """
# Imports
import json
from dataclasses import dataclass
from pathlib import Path

import msgspec
from stouputils.typing import JsonDict

from clairechan.face.actions.dream.measures import CLAUDE, Session, Span, Tokens, typed
from clairechan.face.actions.dream.memory import HOME

# Constants
BATCH_CHARS: int = 300_000
""" The most a digest file holds, which one reader agent reads whole. """
TEXT_CHARS: dict[str, int] = {"USER": 4000, "CLAUDE": 600, "CODEX": 600}
""" How much of a message a digest keeps, by who wrote it. """
ERROR_CHARS: int = 300
ARGUMENT_CHARS: int = 200
SHELLS: tuple[str, ...] = ("Bash", "PowerShell")


# Classes
class Usage(msgspec.Struct, frozen=True):
	input_tokens: int = 0
	cache_creation_input_tokens: int = 0
	cache_read_input_tokens: int = 0
	output_tokens: int = 0


class Block(msgspec.Struct, frozen=True):
	type: str
	text: str = ""
	name: str = ""
	input: dict[str, object] = msgspec.field(default_factory=dict[str, object])
	is_error: bool | None = None


class Message(msgspec.Struct, frozen=True):
	content: str | list[Block] = ""
	id: str = ""
	model: str = ""
	usage: Usage | None = None


class Origin(msgspec.Struct, frozen=True):
	kind: str


class Line(msgspec.Struct, frozen=True, rename="camel"):
	""" A line of a Claude Code transcript, as far as its measures read it. """
	type: str = ""
	timestamp: str = ""
	cwd: str = ""
	is_meta: bool | None = None
	is_compact_summary: bool | None = None
	tool_denial_kind: str = ""
	""" Set on the result of a call the user or a rule refused, which is no error of the tool. """
	origin: Origin | None = None
	""" What sent a message: the user, or another session or a background task. """
	message: Message | None = None


@dataclass(frozen=True)
class Digest:
	""" What one transcript holds between two of its bytes. """
	path: Path
	begin: int
	end: int
	""" The byte after its last whole line, where the next dream starts. """
	header: str
	lines: list[str]
	""" Empty when nothing was said there, or when the transcript is one of the dream itself. """


# Functions
def first_dream_start(path: Path, since: float) -> int:
	""" Where the first dream starts reading a transcript: its start if it was written since then, else its end. """
	stat = path.stat()
	return 0 if stat.st_mtime >= since else stat.st_size


def read_transcript(path: Path, start: int) -> Digest:
	""" What a Claude Code transcript tells from a byte on, up to its last whole line, as `whole_lines` reads it. """
	begin, whole = whole_lines(path, start)
	rows: list[JsonDict] = [json.loads(line) for line in whole.splitlines()]
	told = [(row, lines) for row in rows if (lines := digest_lines(row))]
	if not told or Path(told[0][0]["cwd"]) == HOME:
		return Digest(path, begin, end=begin + len(whole), header="", lines=[])

	agent = path.parent.name == "subagents"
	title = (
		json.loads(path.with_suffix(".meta.json").read_text(encoding="utf-8"))["description"] if agent
		else next((row[key] for row in reversed(rows) for key in ("customTitle", "aiTitle") if key in row), "")
	)
	header = (
		f"## {f'Agent of session {path.parents[1].name}' if agent else f'Session {path.stem}'}: {title}\nEngine: Claude Code\n"
		f"Project: {told[0][0]['cwd']}\nFrom {told[0][0]['timestamp']} to {told[-1][0]['timestamp']}"
	)
	return Digest(path, begin, end=begin + len(whole), header=header, lines=[line for _, lines in told for line in lines])


def whole_lines(path: Path, start: int) -> tuple[int, bytes]:
	""" Where reading a session's file begins, and its lines from there up to its last whole one.

	Args:
		start: Where the last dream stopped. A file shorter than that was written again, and is read from its first byte.
	"""
	begin = start if start <= path.stat().st_size else 0
	with path.open("rb") as file:
		file.seek(begin)
		data = file.read()
	return begin, data[:data.rfind(b"\n") + 1]


def measure_transcript(path: Path, begin: int, end: int) -> Session:
	""" What a Claude Code transcript's lines between two bytes cost and how its tasks went, an agent's holding no task. """
	agent = path.parent.name == "subagents"
	spans = [Span("")]
	seen: set[str] = set()
	with path.open("rb") as file:
		file.seek(begin)
		data = file.read(end - begin)
	cwd = ""
	for line in filter(None, map(decoded, data.splitlines())):
		spans[0].start = spans[0].start or line.timestamp
		cwd = cwd or line.cwd
		if line.message is None:
			continue
		content = line.message.content
		blocks = [Block("text", text=content)] if isinstance(content, str) else content
		if line.type == "user":
			asked(spans, line, blocks, agent=agent)
		elif line.type == "assistant":
			replied(spans[-1], line.message, blocks, seen)
	return Session(CLAUDE, path.stem, path.parents[1].name if agent else "", spans, cwd)


def asked(spans: list[Span], line: Line, blocks: list[Block], *, agent: bool) -> None:
	""" Counts a line the session got: the errors of its tool results, or a task when the user typed it, which an agent never does. """
	spans[-1].errors += sum(bool(block.is_error) and not line.tool_denial_kind for block in blocks if block.type == "tool_result")
	human = (line.origin is None or line.origin.kind == "human") and not (line.is_meta or line.is_compact_summary)
	if not agent and human and (text := next((block.text.strip() for block in blocks if block.type == "text"), "")):
		typed(spans, text, line.timestamp)


def decoded(line: bytes) -> Line | None:
	""" A line of a transcript, None for one whose message takes a shape the measures do not read. """
	try:
		return msgspec.json.decode(line, type=Line)
	except msgspec.ValidationError:
		return None


def replied(span: Span, message: Message, blocks: list[Block], seen: set[str]) -> None:
	""" Counts a line of the model's reply: its tool calls, and its tokens once per message, which is written once per block. """
	for block in blocks:
		if block.type == "tool_use":
			command = block.input.get("command") if block.name in SHELLS else ""
			span.call(command if isinstance(command, str) else "")
	if message.usage is None or message.id in seen:
		return
	seen.add(message.id)
	usage = message.usage
	tokens = Tokens(usage.cache_read_input_tokens, usage.input_tokens, usage.cache_creation_input_tokens, usage.output_tokens)
	span.reply("" if message.model == "<synthetic>" else message.model, tokens)


def digest_lines(row: JsonDict) -> list[str]:
	""" The lines an entry of a transcript adds to a digest, none for what Claude Code writes for itself or for a tool that worked.

	>>> call = {"type": "tool_use", "name": "Bash", "input": {"command": "uv run pytest", "timeout": 60}}
	>>> digest_lines({"type": "assistant", "message": {"content": [{"type": "text", "text": "On it."}, call]}})
	['CLAUDE: On it.', 'TOOL Bash: uv run pytest']
	>>> failed = {"type": "tool_result", "is_error": True, "content": "Exit code 1"}
	>>> digest_lines({"type": "user", "toolDenialKind": "interrupted", "message": {"content": [failed]}})
	['INTERRUPTED: Exit code 1']
	>>> digest_lines({"type": "user", "message": {"content": [{"type": "tool_result", "content": "1 passed"}]}})
	[]
	>>> queued = {"type": "queued_command", "prompt": "Pas ce bleu."}
	>>> [digest_lines({"attachment": queued | sent}) for sent in ({"origin": {"kind": "human"}}, {"commandMode": "prompt"})]
	[['USER: Pas ce bleu.'], ['USER: Pas ce bleu.']]
	"""
	# A message the user sends during a turn is an attachment of that turn, and not a `user` entry
	queued = row.get("attachment", {})
	if queued.get("type") == "queued_command":
		# A headless session's says what it is, and not where it comes from
		sender = "human" if queued.get("commandMode") == "prompt" else "task-notification"
		row = {"type": "user", "message": {"content": queued["prompt"]}, "origin": queued.get("origin") or {"kind": sender}}

	if row.get("type") not in ("user", "assistant") or row.get("isMeta") or row.get("isCompactSummary"):
		return []
	# What a background task or another session sent arrives as a user message too
	if row.get("origin", {"kind": "human"})["kind"] != "human":
		return []

	speaker = "USER" if row["type"] == "user" else "CLAUDE"
	content: str | list[JsonDict] = row["message"]["content"]
	blocks: list[JsonDict] = [{"type": "text", "text": content}] if isinstance(content, str) else content
	lines: list[str] = []
	for block in blocks:
		match block["type"]:
			case "text":
				lines.append(f"{speaker}: {block['text'][:TEXT_CHARS[speaker]]}")
			case "tool_use":
				argument = next((value for value in block["input"].values() if isinstance(value, str)), "")
				lines.append(f"TOOL {block['name']}: {argument[:ARGUMENT_CHARS]}")
			case "tool_result" if block.get("is_error"):
				lines.append(f"{row.get('toolDenialKind', 'error').upper()}: {str(block['content'])[:ERROR_CHARS]}")
			case _:
				pass
	return lines


def batches(digests: list[Digest]) -> list[str]:
	""" The digests as texts of `BATCH_CHARS` at most, a transcript cut between two of them keeping its header in both.

	>>> long = Digest(Path("a.jsonl"), 0, 0, header="## Session a", lines=["USER: " + "x" * 200_000, "CLAUDE: " + "y" * 200_000])
	>>> [text[:25] for text in batches([long])]
	['## Session a\\nUSER: xxxxxx', '## Session a\\nCLAUDE: yyyy']
	"""
	texts: list[dict[str, list[str]]] = []
	room = 0
	for read in digests:
		for line in read.lines:
			if len(line) > room:
				texts.append({})
				room = BATCH_CHARS
			texts[-1].setdefault(read.header, []).append(line)
			room -= len(line)
	return ["\n".join(line for header, lines in text.items() for line in (header, *lines)) for text in texts]

