""" The lines of a `claude --print` session in stream-json: the prompts and permission answers it reads, what it writes back. """
# Imports
import json
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from pathlib import Path

import msgspec
import stouputils as stp
from stouputils.typing import JsonDict, is_generic_instance

from clairechan.claude_code import mcp_servers, peers, thinking
from clairechan.claude_code.transcripts import context_size
from clairechan.claude_code.usage import Measured, Spent, breakdown, spent
from clairechan.paths import APP_DATA

# Constants
FLAGS: tuple[str, ...] = (
	"--print", "--input-format", "--output-format", "--verbose", "--permission-prompt-tool", "--permission-mode", "--model",
	"--mcp-config", "--allowedTools", "--settings", "--append-system-prompt", "--resume", "--session-id", "--add-dir",
	"--effort", "--no-session-persistence", "--tools", "--setting-sources", "--system-prompt", "--fork-session", peers.REPLAY,
	"--allow-account-switch", "--include-partial-messages",
)
""" The options `claude` is started with, which its `--help` must still list. """
OPTIONS: tuple[str, ...] = (
	"--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--permission-prompt-tool", "stdio",
	"--allow-account-switch",
)
""" A session that speaks JSON lines, permission requests included, and goes on with a conversation another account started. """
SEEN: Path = APP_DATA / "stream_lines.json"
""" The field names of the last line of each kind the session wrote, which no `claude` command can produce without a model call. """
FIELDS: dict[str, tuple[str, ...]] = {
	"assistant": ("message",),
	"control_request": ("request_id", "request"), "control_response": ("response",),
	"rate_limit_event": ("rate_limit_info",),
	"result": ("is_error", "session_id"),
	"system": ("subtype", "session_id"), "system/init": ("session_id", "tools", "mcp_servers"),
	"user": ("message",),
}
""" What the app reads of each kind of line. """
ERROR_CHARS: int = 600
""" The most of a failed tool call's error told to the hub. """
RECORDED: dict[Path, dict[str, list[str]]] = {}
""" What each `SEEN` file holds, kept in memory so that a line reads it once, by the file. """


# Classes
@dataclass(frozen=True)
class Started:
	""" The session took its first prompt: `session_id` is the conversation it writes to, `model` the full id of its model. """
	session_id: str
	model: str = ""
	servers: tuple[tuple[str, str], ...] = ()
	""" The MCP servers of the user it loaded beside hers, with their status. """
	tools: tuple[str, ...] = ()
	""" The names of every tool it has, those of the MCP servers as `mcp__<server>__<tool>`. """


@dataclass(frozen=True)
class Asked:
	""" A tool call waits for the user's permission, answered with `answer(request, ...)`. """
	request: str
	tool: str
	input: JsonDict


@dataclass(frozen=True)
class Limits:
	used: dict[str, float]
	allowed: bool
	resets: dict[str, int] = field(default_factory=dict[str, int])


@dataclass(frozen=True)
class Said:
	""" A text the model wrote during a turn, the last one being its reply. """
	text: str


@dataclass(frozen=True)
class Used:
	""" A tool the model called, with its input, and the id its result answers. """
	tool: str
	input: JsonDict
	id: str = ""


@dataclass(frozen=True)
class Result:
	""" What a tool call gave, told only when the hub shows it: its error when it failed, and the pictures it returned. """
	id: str
	failed: bool
	text: str
	images: list[tuple[str, str]]


@dataclass(frozen=True)
class Context:
	""" The tokens the model read for its last step, the size of the conversation it carries. """
	tokens: int


@dataclass(frozen=True)
class Finished:
	""" A turn ended, with its reply, or the error that ended it. """
	failed: bool
	text: str


type Event = Started | Asked | Limits | Said | thinking.Thought | Used | Result | Context | Spent | Finished | Measured | peers.Written
type Image = tuple[str, str]
""" A picture sent with a prompt: its media type, such as image/jpeg, and its bytes in base64. """


# Functions
def prompt(text: str, images: Sequence[Image] = ()) -> str:
	""" The line that sends a prompt, or a slash command such as `/compact`, with the pictures pasted along, the model seeing them.

	>>> prompt("Bonjour")
	'{"type": "user", "message": {"role": "user", "content": "Bonjour"}}\\n'
	>>> json.loads(prompt("Et ça ?", [("image/png", "iVBO")]))["message"]["content"][0]
	{'type': 'image', 'source': {'type': 'base64', 'media_type': 'image/png', 'data': 'iVBO'}}
	"""
	if not images:
		return json.dumps({"type": "user", "message": {"role": "user", "content": text}}) + "\n"
	blocks: list[JsonDict] = [
		{"type": "image", "source": {"type": "base64", "media_type": media_type, "data": data}} for media_type, data in images
	]
	blocks += [{"type": "text", "text": text}] if text else []
	return json.dumps({"type": "user", "message": {"role": "user", "content": blocks}}) + "\n"


def helper(system_prompt: str, model: str = "haiku") -> list[str]:
	""" The arguments of a `claude` that only answers the prompts it reads, as `system_prompt` says, without tools, settings,
	`CLAUDE.md` or a transcript kept: a translator that stays open, so a line does not wait the 4 s `claude` takes to start.

	>>> helper("Translate.")[:6]
	['claude', '-p', '--input-format', 'stream-json', '--output-format', 'stream-json']
	"""
	return [
		"claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--model", model,
		"--effort", "low", "--no-session-persistence", "--tools", "", "--setting-sources", "", "--system-prompt", system_prompt,
	]


def result_of(lines: Iterable[str]) -> str:
	""" The answer of the turn the lines go on with, empty when they end before it.

	>>> result_of(['{"type": "system", "subtype": "init"}', '{"type": "result", "result": "Ok"}', '{"type": "result"}'])
	'Ok'
	>>> result_of([])
	''
	"""
	rows: Iterator[JsonDict] = (json.loads(line) for line in lines)
	return str(next((row.get("result") or "" for row in rows if row.get("type") == "result"), ""))


def control(request: str, subtype: str) -> str:
	""" The line that acts on the running turn: `interrupt` ends it at once as failed, without its Stop hook,
	and `background_tasks` has it go on without the commands and agents it waits for, which run on in the background. """
	return json.dumps({"type": "control_request", "request_id": request, "request": {"subtype": subtype}}) + "\n"


def answer(request: str, tool_input: JsonDict, *, allowed: bool, reason: str = "") -> str:
	""" The line that answers a permission request: the tool runs with its input, or is refused for `reason`.

	>>> json.loads(answer("r1", {"command": "ls"}, allowed=True))["response"]["response"]
	{'behavior': 'allow', 'updatedInput': {'command': 'ls'}}
	>>> json.loads(answer("r1", {}, allowed=False, reason="No."))["response"]["response"]
	{'behavior': 'deny', 'message': 'No.'}
	"""
	decision = {"behavior": "allow", "updatedInput": tool_input} if allowed else {"behavior": "deny", "message": reason}
	response = {"subtype": "success", "request_id": request, "response": decision}
	return json.dumps({"type": "control_response", "response": response}) + "\n"


def read(line: str) -> list[Event]:
	""" Of the messages of an agent the model started, only its tool calls and their results: its texts and its context are its own.

	>>> asked = {"subtype": "can_use_tool", "tool_name": "Write", "input": {}}
	>>> read(json.dumps({"type": "control_request", "request_id": "r1", "request": asked}))
	[Asked(request='r1', tool='Write', input={})]
	>>> info = {"status": "allowed", "unifiedWindows": {"five_hour": {"utilization": 0.08, "resetsAt": 1800000000}}}
	>>> read(json.dumps({"type": "rate_limit_event", "rate_limit_info": info}))
	[Limits(used={'five_hour': 0.08}, allowed=True, resets={'five_hour': 1800000000})]
	>>> blocks = [{"type": "text", "text": "Je regarde."}, {"type": "tool_use", "name": "Read", "input": {"file_path": "a.py"}}]
	>>> read(json.dumps({"type": "assistant", "message": {"content": blocks}}))
	[Said(text='Je regarde.'), Used(tool='Read', input={'file_path': 'a.py'}, id='')]
	>>> read('{"type": "system", "subtype": "init", "session_id": "abc"}'), read('{"type":"result","is_error":false,"result":"Ok"}')
	([Started(session_id='abc', model='', servers=(), tools=())], [Finished(failed=False, text='Ok')])
	"""
	row: JsonDict = json.loads(line)
	match row.get("type"):
		case "system" if row.get("subtype") == "init":
			tools: list[str] = row.get("tools") or []
			return [Started(row["session_id"], str(row.get("model") or ""), mcp_servers.init_servers(row), tuple(tools))]
		case "control_request" if row["request"].get("subtype") == "can_use_tool":
			return [Asked(row["request_id"], row["request"]["tool_name"], row["request"]["input"])]
		case "rate_limit_event":
			info: JsonDict = row["rate_limit_info"]
			windows: dict[str, JsonDict] = info.get("unifiedWindows", {})
			used = {name: float(window["utilization"]) for name, window in windows.items() if "utilization" in window}
			resets = {name: int(at) for name in used if (at := windows[name].get("resetsAt"))}
			return [Limits(used, info.get("status") != "rejected", resets)]
		case "assistant" if row.get("parent_tool_use_id") is None:
			usage: JsonDict | None = row["message"].get("usage")
			return blocks(row) + ([Context(context_size(usage))] if usage else [])
		case "assistant":
			return [found for found in blocks(row) if isinstance(found, Used)]
		case "user" if isinstance(row["message"].get("content"), list):
			return [found for block in row["message"]["content"] if (found := result(block))]
		case "user" if told := peers.written_by_peer(row.get("origin"), str(row["message"].get("content"))):
			return [peers.Written(told)]
		case "control_response":
			answered: JsonDict = row["response"].get("response") or {}
			return [Measured(breakdown(answered))] if "categories" in answered else []
		case "result":
			ended = Finished(failed := bool(row["is_error"]), str(row.get("result") or (failed and row.get("subtype")) or ""))
			return [spent(row), ended] if "usage" in row else [ended]
		case _:
			return []


def blocks(row: JsonDict) -> list[Event]:
	""" The texts, reasoning and tool calls of a line of the model, whose notes to the user are thinking blocks the line numbers. """
	found: list[Event] = []
	for index, block in enumerate(row["message"].get("content", [])):
		if block.get("type") == "tool_use":
			found.append(Used(block["name"], block.get("input", {}), str(block.get("id") or "")))
		elif text := (block.get("text") or block.get("thinking") or "").strip():
			is_said = block["type"] == "text" or index in row.get("narration_block_indexes", ())
			found.append(Said(text) if is_said else thinking.Thought(text))
	return found


def result(block: JsonDict) -> Result | None:
	""" What a tool result block of the session tells the hub, None when it neither failed nor returned a picture.

	>>> result({"type": "tool_result", "tool_use_id": "t1", "is_error": True, "content": [{"type": "text", "text": "Exit 1"}]})
	Result(id='t1', failed=True, text='Exit 1', images=[])
	"""
	if block.get("type") != "tool_result":
		return None
	failed, content = bool(block.get("is_error")), block.get("content")
	images = pictures(content)
	parts = msgspec.convert(content, list[object]) if isinstance(content, list) else [content]
	text = "\n".join(str(part.get("text", "")) if is_generic_instance(part, dict[str, object]) else str(part or "") for part in parts)
	error = peers.refusal(text) or (text.strip() if failed else "")
	found = Result(str(block.get("tool_use_id") or ""), failed or bool(error), error[:ERROR_CHARS], images)
	return found if found.failed or images else None


def pictures(value: object) -> list[Image]:
	""" The pictures in what a tool returned, whichever shape holds them: an image block of the model's messages, an image of an
	MCP tool, or the file a `Read` gives in a hook's `tool_response`.

	>>> pictures([{"type": "image", "data": "iVBO", "mimeType": "image/png"}, {"type": "text", "text": "ok"}])
	[('image/png', 'iVBO')]
	>>> pictures({"content": [{"type": "image", "file": {"base64": "/9j/", "type": "image/jpeg"}}]}), pictures("text")
	([('image/jpeg', '/9j/')], [])
	"""
	if isinstance(value, list):
		return [found for item in msgspec.convert(value, list[object]) for found in pictures(item)]
	if not isinstance(value, dict):
		return []

	fields = msgspec.convert(value, dict[str, object])
	data = fields.get("data") or fields.get("base64")
	types = (str(fields.get(key, "")) for key in ("media_type", "mimeType", "type"))
	media_type = next((found for found in types if found.startswith("image/")), "")
	if isinstance(data, str) and media_type:
		return [(media_type, data)]
	return [found for item in fields.values() for found in pictures(item)]


def record(line: str) -> None:
	""" Keeps the field names of the last line of each kind the app reads, which `broken_lines` checks. """
	row: JsonDict = json.loads(line)
	kind = "system/init" if row.get("subtype") == "init" else row.get("type", "")
	if kind not in FIELDS:
		return

	if (seen := RECORDED.get(SEEN)) is None:
		seen = RECORDED[SEEN] = json.loads(SEEN.read_text(encoding="utf-8")) if SEEN.exists() else {}
	if set(seen.get(kind, ())) != set(row):
		seen[kind] = list(row)
		with stp.super_open(SEEN, "w") as file:
			file.write(json.dumps(seen))


def broken_lines() -> str | None:
	""" What the app reads of the lines recorded that one does not have, None when they have it all. """
	seen: dict[str, list[str]] = json.loads(SEEN.read_text(encoding="utf-8")) if SEEN.exists() else {}
	for kind, fields in seen.items():
		if missing := [field for field in FIELDS.get(kind, ()) if field not in fields]:
			return f"a {kind} line has no {missing[0]}"
	return None


def missing_flags(help_text: str, flags: tuple[str, ...] = FLAGS) -> list[str]:
	""" The flags `claude --help` does not list.

	>>> missing_flags("  --resume <id>  Continue", ("--resume", "--session-id"))
	['--session-id']
	"""
	return [flag for flag in flags if flag not in help_text]

