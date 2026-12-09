""" The lines of a `claude --print` session in stream-json: the prompts and permission answers it reads, what it writes back. """
# Imports
import json
import threading
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.claude_code import mcp_servers
from clairechan.claude_code.transcripts import context_size, is_prompt, replies
from clairechan.config import APP_DATA

# Constants
FLAGS: tuple[str, ...] = (
	"--print", "--input-format", "--output-format", "--verbose", "--permission-prompt-tool", "--permission-mode", "--model",
	"--agents", "--mcp-config", "--allowedTools", "--settings", "--append-system-prompt", "--resume", "--session-id", "--add-dir",
	"--effort", "--no-session-persistence", "--tools", "--setting-sources", "--system-prompt", "--fork-session",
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
	"control_response": ("response",),
	"rate_limit_event": ("rate_limit_info",),
	"result": ("is_error", "session_id"),
	"system": ("subtype", "session_id"),
	"system/init": ("session_id", "tools", "mcp_servers"),
	"user": ("message",),
}
""" What the app reads of each kind of line. """
ERROR_CHARS: int = 600
""" The most of a failed tool call's error told to the hub. """
RECORDED: dict[Path, dict[str, list[str]]] = {}
""" What each `SEEN` file holds, kept in memory so that a line reads it once, by the file. """
RECORDING: threading.Lock = threading.Lock()
""" Held while a line is recorded: each session records from its own thread. """
USAGE_KINDS: tuple[str, ...] = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
PRICES: dict[str, tuple[float, float, float, float]] = {
	"claude-fable-5-2": (8.0, 40.0, 0.20, 16.0),
	"claude-opus-5-5": (4.0, 20.0, 0.20, 8.0),
	"claude-sonnet-5-5": (2.0, 10.0, 0.10, 4.0),
	"claude-haiku-5-5": (0.10, 0.50, 0.01, 0.20),
}
""" Dollars per million tokens through the API, in the order of `USAGE_KINDS`.
A cache write costs twice the input, as Claude Code keeps its cache for an hour. A model missing here costs 0. """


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
	""" How much of each window of the plan's limits is used, from 0 to 1, by the window's name, and whether calls still pass. """
	used: dict[str, float]
	allowed: bool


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
class Spent:
	""" What a turn used, told just before it ends: its tokens, by kind, what they would cost through the API, how long it took,
	and the model's steps. """
	input: int
	output: int
	cache_read: int
	cache_write: int
	cost: float
	duration_ms: int
	steps: int


@dataclass(frozen=True)
class Finished:
	""" A turn ended, with its reply, or the error that ended it. """
	failed: bool
	text: str


@dataclass(frozen=True)
class Measured:
	""" What fills the context, as `measure` asked it, in the shape `breakdown` gives. """
	breakdown: JsonDict


type Event = Started | Asked | Limits | Said | Used | Result | Context | Spent | Finished | Measured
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


def interrupt(request: str) -> str:
	""" The line that stops the running turn at once: the session ends it as failed, without its Stop hook, and waits for a prompt.

	>>> json.loads(interrupt("stop-1"))["request"]
	{'subtype': 'interrupt'}
	"""
	return json.dumps({"type": "control_request", "request_id": request, "request": {"subtype": "interrupt"}}) + "\n"


def measure(request: str) -> str:
	""" The line that asks what fills the context, answered without a model call.
	The total comes from the last step's usage and each category is counted by the token counting endpoint,
	as the local estimates of `summary` put most of the system prompt in Messages.

	>>> json.loads(measure("context-1"))["request"]
	{'subtype': 'get_context_usage', 'detail': 'full'}
	>>> measured = {"categories": [], "totalTokens": 0, "maxTokens": 1000}
	>>> read(json.dumps({"type": "control_response", "response": {"subtype": "success", "response": measured}}))[0]
	Measured(breakdown={'model': '', 'used': 0, 'window': 1000, 'categories': [], 'mcp_tools': [], 'mcp_deferred': [], 'agents': []})
	>>> read(json.dumps({"type": "control_response", "response": {"subtype": "error", "error": "busy"}}))
	[]
	"""
	asked = {"subtype": "get_context_usage", "detail": "full"}
	return json.dumps({"type": "control_request", "request_id": request, "request": asked}) + "\n"


def breakdown(usage: JsonDict) -> JsonDict:
	""" What the hub shows of the answer to `measure`: the model, the tokens used of the window, each category of the context,
	its `kind` being used, free, buffer (kept for compaction) or deferred (tools out of the window),
	and the names of the MCP tools loaded, of those deferred, and of the custom agents.

	>>> row = {"id": "messages", "name": "Messages", "tokens": 900, "color": "x", "kind": "used"}
	>>> tools = [{"name": "a", "isLoaded": True}, {"name": "b", "isLoaded": False}, {"name": "c"}]
	>>> usage = {"categories": [row], "totalTokens": 900, "maxTokens": 9000, "mcpTools": tools, "agents": [{"agentType": "w"}]}
	>>> shown = breakdown(usage)
	>>> shown["categories"], shown["mcp_tools"], shown["mcp_deferred"], shown["agents"]
	([{'id': 'messages', 'name': 'Messages', 'tokens': 900, 'kind': 'used'}], ['a'], ['b', 'c'], ['w'])
	"""
	tools: list[JsonDict] = usage.get("mcpTools") or []
	agents: list[JsonDict] = usage.get("agents") or []
	categories: list[JsonDict] = usage["categories"]
	return {
		"model": str(usage.get("model") or ""), "used": int(usage["totalTokens"]), "window": int(usage["maxTokens"]),
		"categories": [
			{"id": str(row.get("id") or row["name"]), "name": str(row["name"]), "tokens": int(row["tokens"]), "kind": str(row["kind"])}
			for row in categories
		],
		"mcp_tools": [str(tool["name"]) for tool in tools if tool.get("isLoaded")],
		"mcp_deferred": [str(tool["name"]) for tool in tools if not tool.get("isLoaded")],
		"agents": [str(agent.get("agentType") or "") for agent in agents],
	}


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
	[Said(text='Je regarde.'), Used(tool='Read', input={'file_path': 'a.py'}, id='')]
	>>> read('{"type": "system", "subtype": "init", "session_id": "abc"}'), read('{"type":"result","is_error":false,"result":"Ok"}')
	([Started(session_id='abc', model='', servers=(), tools=())], [Finished(failed=False, text='Ok')])
	"""
	row: JsonDict = json.loads(line)
	match row.get("type"):
		case "system" if row.get("subtype") == "init":
			names: list[object] = row.get("tools") or []
			tools = tuple(str(tool) for tool in names)
			return [Started(row["session_id"], str(row.get("model") or ""), mcp_servers.init_servers(row), tools)]
		case "control_request" if row["request"].get("subtype") == "can_use_tool":
			return [Asked(row["request_id"], row["request"]["tool_name"], row["request"]["input"])]
		case "rate_limit_event":
			info: JsonDict = row["rate_limit_info"]
			windows: dict[str, JsonDict] = info.get("unifiedWindows", {})
			used = {name: float(window["utilization"]) for name, window in windows.items() if "utilization" in window}
			return [Limits(used, info.get("status") != "rejected")]
		case "assistant" if row.get("parent_tool_use_id") is None:
			usage: JsonDict | None = row["message"].get("usage")
			return blocks(row["message"].get("content", [])) + ([Context(context_size(usage))] if usage else [])
		case "user" if row.get("parent_tool_use_id") is None and isinstance(row["message"].get("content"), list):
			return [found for block in row["message"]["content"] if (found := result(block))]
		case "control_response":
			answered: JsonDict = row["response"].get("response") or {}
			return [Measured(breakdown(answered))] if "categories" in answered else []
		case "result":
			ended = Finished(bool(row["is_error"]), str(row.get("result") or row.get("subtype") or ""))
			return [spent(row), ended] if "usage" in row else [ended]
		case _:
			return []


def spent(row: JsonDict) -> Spent:
	""" What the `result` line of a turn tells it used, read along with the size of each step's context.

	>>> usage = {"input_tokens": 3, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 500, "output_tokens": 40}
	>>> read(json.dumps({"type": "assistant", "message": {"content": [], "usage": usage}}))
	[Context(tokens=9503)]
	>>> line = {"type": "result", "is_error": False, "result": "Ok", "usage": usage, "total_cost_usd": 0.02, "duration_ms": 1500}
	>>> read(json.dumps(line | {"num_turns": 2}))[0]
	Spent(input=3, output=40, cache_read=9000, cache_write=500, cost=0.02, duration_ms=1500, steps=2)
	"""
	usage: JsonDict = row.get("usage") or {}
	return Spent(
		int(usage.get("input_tokens") or 0), int(usage.get("output_tokens") or 0),
		int(usage.get("cache_read_input_tokens") or 0), int(usage.get("cache_creation_input_tokens") or 0),
		float(row.get("total_cost_usd") or 0), int(row.get("duration_ms") or 0), int(row.get("num_turns") or 0),
	)


def spent_in_transcript(rows: Sequence[JsonDict]) -> tuple[Spent, int, str]:
	""" What the last turn of a transcript used, as the `result` line of a headless session tells it, with the context it ended on
	and the full id of its model. A transcript keeps no price, so the cost is what its tokens would cost through the API.

	>>> usage = {"input_tokens": 3, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 500, "output_tokens": 40}
	>>> reply = {"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-5", "usage": usage, "content": []}}
	>>> again = reply | {"message": reply["message"] | {"id": "m2"}}
	>>> ended = {"type": "system", "subtype": "turn_duration", "durationMs": 1500}
	>>> before, prompt = ({"type": "user", "message": {"content": text}} for text in ("Avant", "Et là ?"))
	>>> spent_in_transcript([before, reply, prompt, again, again, ended])
	(Spent(input=3, output=40, cache_read=9000, cache_write=500, cost=0.006612, duration_ms=1500, steps=1), 9503, 'claude-opus-5-5')
	"""
	start = max((index for index, row in enumerate(rows) if is_prompt(row)), default=0)
	turn = [row for row in rows[start:] if not row.get("isSidechain")]
	# An interrupted turn ends on a reply Claude Code writes itself, which no model gave
	messages = [message for message in replies(turn) if message.get("model") != "<synthetic>"]
	usages: list[JsonDict] = [message["usage"] for message in messages]
	totals = {kind: sum(int(usage.get(kind) or 0) for usage in usages) for kind in USAGE_KINDS}
	duration = next((int(row["durationMs"]) for row in reversed(turn) if row.get("subtype") == "turn_duration"), 0)
	model = str(messages[-1].get("model") or "") if messages else ""
	prices = PRICES.get(model, (0.0,) * len(USAGE_KINDS))
	spent = Spent(
		totals["input_tokens"], totals["output_tokens"], totals["cache_read_input_tokens"], totals["cache_creation_input_tokens"],
		sum(totals[kind] * price for kind, price in zip(USAGE_KINDS, prices, strict=True)) / 1_000_000, duration, len(messages),
	)
	return spent, context_size(usages[-1]) if usages else 0, model


def blocks(content: list[JsonDict]) -> list[Event]:
	""" The texts and tool calls of a message of the model, leaving out its thinking. """
	found: list[Event] = []
	for block in content:
		if block.get("type") == "text" and block.get("text", "").strip():
			found.append(Said(block["text"]))
		elif block.get("type") == "tool_use":
			found.append(Used(block["name"], block.get("input", {}), str(block.get("id") or "")))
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
	if not failed and not images:
		return None
	parts = cast(list[object], content) if isinstance(content, list) else [content]
	text = "\n".join(str(cast(JsonDict, part).get("text", "")) if isinstance(part, dict) else str(part or "") for part in parts)
	return Result(str(block.get("tool_use_id") or ""), failed, text.strip()[:ERROR_CHARS] if failed else "", images)


def pictures(value: object) -> list[Image]:
	""" The pictures in what a tool returned, whichever shape holds them: an image block of the model's messages, an image of an
	MCP tool, or the file a `Read` gives in a hook's `tool_response`.

	>>> pictures([{"type": "image", "data": "iVBO", "mimeType": "image/png"}, {"type": "text", "text": "ok"}])
	[('image/png', 'iVBO')]
	>>> pictures({"type": "image", "file": {"base64": "/9j/", "type": "image/jpeg"}}), pictures("text")
	([('image/jpeg', '/9j/')], [])
	"""
	if isinstance(value, list):
		return [found for item in cast(list[object], value) for found in pictures(item)]
	if not isinstance(value, dict):
		return []

	fields = cast(JsonDict, value)
	data = fields.get("data") or fields.get("base64")
	types = (str(fields.get(key, "")) for key in ("media_type", "mimeType", "type"))
	media_type = next((found for found in types if found.startswith("image/")), "")
	if isinstance(data, str) and media_type:
		return [(media_type, data)]
	return [found for item in fields.values() if isinstance(item, (dict, list)) for found in pictures(cast(object, item))]


def record(line: str) -> None:
	""" Keeps the field names of the last line of each kind the app reads, which `broken_lines` checks. """
	row: JsonDict = json.loads(line)
	kind = row.get("type", "")
	if kind == "system" and row.get("subtype") == "init":
		kind = "system/init"
	if kind not in FIELDS:
		return

	with RECORDING:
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

