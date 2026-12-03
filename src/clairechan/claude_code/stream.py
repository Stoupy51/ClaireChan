""" The lines of a `claude --print` session in stream-json: the prompts and permission answers it reads, what it writes back. """
# Imports
import json
import threading
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from stouputils.typing import JsonDict

from clairechan.config import APP_DATA

# Constants
FLAGS: tuple[str, ...] = (
	"--print", "--input-format", "--output-format", "--verbose", "--permission-prompt-tool", "--permission-mode", "--model",
	"--agents", "--mcp-config", "--allowedTools", "--settings", "--append-system-prompt-file", "--resume", "--session-id", "--add-dir",
)
""" The options `claude` is started with, which its `--help` must still list. """
OPTIONS: tuple[str, ...] = (
	"--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--permission-prompt-tool", "stdio",
)
""" A session that reads prompts and writes events as JSON lines, and asks its permissions on the same pipes. """
SEEN: Path = APP_DATA / "stream_lines.json"
""" The field names of the last line of each kind the session wrote, which no `claude` command can produce without a model call. """
FIELDS: dict[str, tuple[str, ...]] = {
	"assistant": ("message",),
	"control_request": ("request_id", "request"),
	"rate_limit_event": ("rate_limit_info",),
	"result": ("is_error", "session_id"),
	"system": ("subtype", "session_id"),
}
""" What the app reads of each kind of line. """
RECORDED: dict[Path, dict[str, list[str]]] = {}
""" What each `SEEN` file holds, kept in memory so that a line reads it once, by the file. """
RECORDING: threading.Lock = threading.Lock()
""" Held while a line is recorded: each session records from its own thread. """


# Classes
@dataclass(frozen=True)
class Started:
	""" The session took its first prompt: `session_id` is the conversation it writes to. """
	session_id: str


@dataclass(frozen=True)
class Asked:
	""" A tool call waits for the user's permission, answered with `answer(request, ...)`. """
	request: str
	tool: str
	input: JsonDict


@dataclass(frozen=True)
class Limits:
	""" How much of each window of the plan's limits is used, from 0 to 1, by the window's name, and whether calls still pass. """
	used: dict[str, float]
	allowed: bool


@dataclass(frozen=True)
class Said:
	""" A text the model wrote during a turn, the last one being its reply. """
	text: str


@dataclass(frozen=True)
class Used:
	""" A tool the model called, with its input. """
	tool: str
	input: JsonDict


@dataclass(frozen=True)
class Finished:
	""" A turn ended, with its reply, or the error that ended it. """
	failed: bool
	text: str


type Event = Started | Asked | Limits | Said | Used | Finished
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


def interrupt(request: str) -> str:
	""" The line that stops the running turn at once: the session ends it as failed, without its Stop hook, and waits for a prompt.

	>>> json.loads(interrupt("stop-1"))["request"]
	{'subtype': 'interrupt'}
	"""
	return json.dumps({"type": "control_request", "request_id": request, "request": {"subtype": "interrupt"}}) + "\n"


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
	""" What a line the session wrote tells the app, nothing for the many it does not read.

	>>> asked = {"subtype": "can_use_tool", "tool_name": "Write", "input": {}}
	>>> read(json.dumps({"type": "control_request", "request_id": "r1", "request": asked}))
	[Asked(request='r1', tool='Write', input={})]
	>>> info = {"status": "allowed", "unifiedWindows": {"five_hour": {"utilization": 0.08}, "seven_day": {"utilization": 0.5}}}
	>>> read(json.dumps({"type": "rate_limit_event", "rate_limit_info": info}))
	[Limits(used={'five_hour': 0.08, 'seven_day': 0.5}, allowed=True)]
	>>> blocks = [{"type": "text", "text": "Je regarde."}, {"type": "tool_use", "name": "Read", "input": {"file_path": "a.py"}}]
	>>> read(json.dumps({"type": "assistant", "message": {"content": blocks}}))
	[Said(text='Je regarde.'), Used(tool='Read', input={'file_path': 'a.py'})]
	>>> read('{"type": "system", "subtype": "init", "session_id": "abc"}'), read('{"type":"result","is_error":false,"result":"Ok"}')
	([Started(session_id='abc')], [Finished(failed=False, text='Ok')])
	"""
	row: JsonDict = json.loads(line)
	match row.get("type"):
		case "system" if row.get("subtype") == "init":
			return [Started(row["session_id"])]
		case "control_request" if row["request"].get("subtype") == "can_use_tool":
			return [Asked(row["request_id"], row["request"]["tool_name"], row["request"]["input"])]
		case "rate_limit_event":
			info: JsonDict = row["rate_limit_info"]
			windows: dict[str, JsonDict] = info.get("unifiedWindows", {})
			used = {name: float(window["utilization"]) for name, window in windows.items() if "utilization" in window}
			return [Limits(used, info.get("status") != "rejected")]
		case "assistant" if row.get("parent_tool_use_id") is None:
			return blocks(row["message"].get("content", []))
		case "result":
			return [Finished(bool(row["is_error"]), str(row.get("result") or row.get("subtype") or ""))]
		case _:
			return []


def blocks(content: list[JsonDict]) -> list[Event]:
	""" The texts and tool calls of a message of the model, leaving out its thinking. """
	found: list[Event] = []
	for block in content:
		if block.get("type") == "text" and block.get("text", "").strip():
			found.append(Said(block["text"]))
		elif block.get("type") == "tool_use":
			found.append(Used(block["name"], block.get("input", {})))
	return found


def record(line: str) -> None:
	""" Keeps the field names of the last line of each kind the app reads, which `broken_lines` checks. """
	row: JsonDict = json.loads(line)
	kind = row.get("type", "")
	if kind not in FIELDS:
		return
	with RECORDING:
		if (seen := RECORDED.get(SEEN)) is None:
			seen = RECORDED[SEEN] = json.loads(SEEN.read_text(encoding="utf-8")) if SEEN.exists() else {}
		if set(seen.get(kind, ())) != set(row):
			seen[kind] = list(row)
			SEEN.write_text(json.dumps(seen), encoding="utf-8")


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

