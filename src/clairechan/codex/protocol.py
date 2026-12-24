""" The JSON-RPC lines of `codex app-server` (checked on codex-cli 0.169): the requests a runner sends, and what it reads back.

One JSON object per line, without a "jsonrpc" field: a request has an `id` and a `method`, its answer the same `id` and a
`result` or an `error`, a notification a `method` alone. The server also sends requests, its approvals, which wait for an answer.
"""
# Imports
import json
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from stouputils.typing import JsonDict

from clairechan.claude_code.stream import Asked, Event, Finished, Image, Limits, Said
from clairechan.claude_code.usage import Measured
from clairechan.codex.shell import unwrapped
from clairechan.conversations.permission import QUESTION_TOOL, mask_text
from clairechan.hub_protocol.events import tool_of
from clairechan.hub_protocol.to_hub import Tool

# Constants
CLIENT: dict[str, str] = {"name": "clairechan", "title": "ClaireChan", "version": "1"}
APPROVALS: dict[str, str] = {"item/commandExecution/requestApproval": "shell", "item/fileChange/requestApproval": "edit"}
""" The server's requests that ask the user's permission, and the tool each one is for. """
LIMIT_ERRORS: frozenset[str] = frozenset({"usageLimitExceeded", "rateLimitExceeded"})
""" The errors of a turn that mean the account reached its limits. """
WINDOWS: dict[int, str] = {300: "five_hour", 10080: "seven_day"}
""" The names Claude Code gives to the windows Codex counts in minutes. """


# Classes
@dataclass(frozen=True)
class Answered:
	""" The answer to one of the runner's requests: its `result`, or its `error` message. """
	id: int
	result: JsonDict
	error: str


@dataclass(frozen=True)
class Refused:
	""" A request of the server the runner does not handle, such as a question to the user: it is declined. """
	id: int


@dataclass(frozen=True)
class Begun:
	""" A turn started, which `turn/interrupt` stops by its id. """
	turn: str


@dataclass(frozen=True)
class Tokens:
	""" Input, cached input and output tokens of the latest step. """
	read: int
	cached: int
	written: int
	response: str = ""


type Message = Tokens | Answered | Refused | Begun | Event | Tool


# Functions
def request(number: int, method: str, params: JsonDict) -> str:
	""" The line of a request.

	>>> request(1, "thread/resume", {"threadId": "t1"})
	'{"id": 1, "method": "thread/resume", "params": {"threadId": "t1"}}\\n'
	"""
	return json.dumps({"id": number, "method": method, "params": params}) + "\n"


def notification(method: str) -> str:
	return json.dumps({"method": method}) + "\n"


def answer(number: int, *, allowed: bool) -> str:
	""" The line that answers an approval of the server.

	>>> answer(7, allowed=False)
	'{"id": 7, "result": {"decision": "decline"}}\\n'
	"""
	return json.dumps({"id": number, "result": {"decision": "accept" if allowed else "decline"}}) + "\n"


def answers(number: int, tool_input: JsonDict, *, allowed: bool) -> str:
	""" Translate the hub's answers by question text to the ids of Codex's questions. """
	picks: dict[str, str] = tool_input.get("answers", {}) if allowed else {}
	replies: dict[str, dict[str, list[str]]] = {
		row["id"]: {"answers": [picks[row["question"]]] if row["question"] in picks else []}
		for row in tool_input["questions"]
	}
	return json.dumps({"id": number, "result": {"answers": replies}}) + "\n"


def turn(thread: str, text: str, images: Sequence[Image] = ()) -> JsonDict:
	""" The parameters of a turn that sends a prompt, with the pictures pasted along as data URLs.

	>>> turn("t1", "Et ça ?", [("image/png", "iVBO")])["input"][0]
	{'type': 'image', 'url': 'data:image/png;base64,iVBO'}
	"""
	pictures: list[dict[str, str]] = [{"type": "image", "url": f"data:{media_type};base64,{data}"} for media_type, data in images]
	return {"threadId": thread, "input": [*pictures, {"type": "text", "text": text, "text_elements": []}]}


def thread(cwd: str, instructions: str, resumed: str = "", *, reviewer: str = "") -> JsonDict:
	""" The parameters of a thread that works in `cwd`, asking before what its sandbox does not allow, resumed when given. """
	params: JsonDict = {
		"cwd": cwd, "approvalPolicy": "on-request", "sandbox": "workspace-write", "developerInstructions": instructions,
	}
	if reviewer in ("auto_review", "user"):
		params["approvalsReviewer"] = reviewer
	return {"threadId": resumed, **params} if resumed else params


def identity(thread_id: str, text: str) -> dict[str, object]:
	""" The model resolved by the server, appended as a developer message even on a resumed thread. """
	item = {"type": "message", "role": "developer", "content": [{"type": "input_text", "text": text}]}
	return {"threadId": thread_id, "items": [item]}


def interrupt(thread: str, turn: str) -> JsonDict:
	""" The parameters of `turn/interrupt`, which stops a running turn.

	>>> interrupt("t1", "tu1")
	{'threadId': 't1', 'turnId': 'tu1'}
	"""
	return {"threadId": thread, "turnId": turn}


def read(line: str) -> list[Message]:
	""" What a line of the server tells the runner, nothing for the many it does not read.

	>>> read('{"id": 2, "result": {"thread": {"id": "t1"}}}')
	[Answered(id=2, result={'thread': {'id': 't1'}}, error='')]
	>>> read('{"id": 5, "method": "item/commandExecution/requestApproval", "params": {"command": "rm -r build", "reason": "?"}}')
	[Asked(request='5', tool='shell', input={'command': 'rm -r build', 'reason': '?'})]
	>>> read('{"method": "turn/started", "params": {"threadId": "t1", "turn": {"id": "tu1", "items": [], "status": "inProgress"}}}')
	[Begun(turn='tu1')]
	"""
	row: JsonDict = json.loads(line)
	method: str = row.get("method", "")
	params: JsonDict = row.get("params") or {}
	if "id" in row and not method:
		error: JsonDict = row.get("error") or {}
		return [Answered(row["id"], row.get("result") or {}, str(error.get("message", "")))]

	if "id" in row and method == "item/tool/requestUserInput":
		questions: list[JsonDict] = [{**question, "options": question.get("options") or []} for question in params["questions"]]
		return [Asked(str(row["id"]), QUESTION_TOOL, {"questions": questions})]
	if "id" in row:
		return [Asked(str(row["id"]), APPROVALS[method], approval_input(params))] if method in APPROVALS else [Refused(row["id"])]
	return notified(method, params)


def notified(method: str, params: JsonDict) -> list[Message]:
	""" What a notification of the server tells: the start of a turn, an item of it, the limits, what fills the context,
	or the end of a turn.

	>>> primary = {"usedPercent": 2, "windowDurationMins": 300, "resetsAt": 1800000000}
	>>> notified("account/rateLimits/updated", {"rateLimits": {"primary": primary}})
	[Limits(used={'five_hour': 0.02}, allowed=True, resets={'five_hour': 1800000000})]
	>>> usage = {"last": {"totalTokens": 15985}, "total": {"totalTokens": 40210}, "modelContextWindow": 258400}
	>>> notified("thread/tokenUsage/updated", {"tokenUsage": usage})[0].breakdown["categories"][0]
	{'id': 'used', 'name': 'Used', 'tokens': 15985, 'kind': 'used'}
	>>> quota = {"message": "Quota", "codexErrorInfo": "usageLimitExceeded"}
	>>> notified("turn/completed", {"turn": {"status": "failed", "error": quota}})
	[Limits(used={}, allowed=False, resets={}), Finished(failed=True, text='Quota')]
	"""
	match method:
		case "turn/started":
			return [Begun(str(params["turn"]["id"]))]
		case "item/completed":
			return item(params["item"])
		case "account/rateLimits/updated":
			return [limits(params["rateLimits"])]
		case "thread/tokenUsage/updated" if window := params["tokenUsage"].get("modelContextWindow"):
			last = params["tokenUsage"]["last"]
			measures: list[Message] = [measured(int(last["totalTokens"]), int(window))]
			if "inputTokens" in last:
				measures.append(Tokens(int(last["inputTokens"]), int(last.get("cachedInputTokens", 0)), int(last["outputTokens"])))
			return measures
		case "turn/completed":
			return finished(params["turn"])
		case _:
			return []


def item(entry: JsonDict) -> list[Message]:
	""" A step of a turn: a text of the model, or a tool it used. """
	match entry.get("type"):
		case "agentMessage" if entry.get("phase") != "final_answer" and entry.get("text"):
			return [Said(entry["text"])]
		case "commandExecution":
			command = mask_text(unwrapped(entry["command"]))
			match entry.get("commandActions"):
				case [{"type": "read", "path": str(path)}]:
					return [Tool(tool="Read", input={"file_path": path, "command": command})]
				case [{"type": "search", "query": str(query)}]:
					return [Tool(tool="Grep", input={"pattern": mask_text(query), "command": command})]
				case _:
					return [Tool(tool="shell", input={"command": command})]
		case "fileChange" if entry["status"] == "completed":
			return [file_edit(change["path"], change["kind"]["type"], change["diff"]) for change in entry["changes"]]
		case "mcpToolCall":
			# Codex gives null for a call without arguments
			return [tool_of(f"{entry['server']}.{entry['tool']}", entry["arguments"] or {})]
		case _:
			return []


def file_edit(path: str, kind: str, diff: str) -> Tool:
	""" Codex gives the whole file for a creation or deletion and a unified diff for an update. """
	if kind == "add":
		added, removed = len(diff.splitlines()), 0
	elif kind == "delete":
		added, removed = 0, len(diff.splitlines())
	else:
		body = diff.partition("@@")[2].splitlines()
		added = sum(line.startswith("+") for line in body)
		removed = sum(line.startswith("-") for line in body)
	return Tool(tool="Edit", input={"file_path": path}, added=added, removed=removed)


def activity(path: Path, offset: int | None, turn: str) -> tuple[int | None, list[str | Tokens]]:
	""" Calls and per-response usage. Only the rollout counts compaction and identifies repeated responses.
	A None offset starts at the end so that resuming a thread never publishes its history. """
	items: list[str | Tokens] = []
	try:
		with path.open("rb") as file:
			if offset is None:
				return file.seek(0, os.SEEK_END), []
			file.seek(offset)
			for line in file:
				if not line.endswith(b"\n"):
					break
				offset += len(line)
				if not any(tag in line for tag in (b'"custom_tool_call"', b'"function_call"', b'"token_usage_record"')):
					continue
				match json.loads(line):
					case {"type": "token_usage_record", "payload": {
						"turn_id": current, "response_id": str(response), "usage": {
							"input_tokens": int(read), "cached_input_tokens": int(cached), "output_tokens": int(written),
						},
					}} if current == turn:
						items.append(Tokens(read, cached, written, response))
					case {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": str(code)}}:
						items.append(mask_text(code))
					case {"type": "response_item", "payload": {
						"type": "function_call", "name": "exec_command", "arguments": str(args),
					}}:
						items.append(mask_text(args))
					case _:
						pass
	except FileNotFoundError:
		return offset or 0, items
	except (OSError, ValueError):
		pass
	return offset, items


def limits(snapshot: JsonDict) -> Limits:
	""" What the account used of each window of its limits, and whether its calls still pass. """
	windows = {
		WINDOWS.get(window.get("windowDurationMins") or 0, key): window
		for key in ("primary", "secondary") if (window := snapshot.get(key))
	}
	used = {name: float(window["usedPercent"]) / 100 for name, window in windows.items()}
	resets = {name: int(at) for name, window in windows.items() if (at := window.get("resetsAt"))}
	return Limits(used, not snapshot.get("rateLimitReachedType") and not snapshot.get("spendControlReached"), resets)


def measured(used: int, window: int) -> Measured:
	""" What fills a thread's context as Codex tells it: the tokens of its last step, of its model's window, without categories. """
	categories: list[JsonDict] = [
		{"id": "used", "name": "Used", "tokens": used, "kind": "used"},
		{"id": "free_space", "name": "Free space", "tokens": max(0, window - used), "kind": "free"},
	]
	return Measured({
		"model": "", "used": used, "window": window, "categories": categories, "mcp_tools": [], "mcp_deferred": [], "agents": [],
	})


def finished(entry: JsonDict) -> list[Message]:
	""" The end of a turn: its reply, the last text of the model, or its error, which may be the account's limits. """
	error: JsonDict = entry.get("error") or {}
	if entry.get("status") != "completed" or error:
		ended: list[Message] = [Limits({}, allowed=False)] if error.get("codexErrorInfo") in LIMIT_ERRORS else []
		return [*ended, Finished(failed=True, text=str(error.get("message") or entry.get("status") or "failed"))]
	texts = [item.get("text", "") for item in entry.get("items", []) if item.get("type") == "agentMessage"]
	return [Finished(failed=False, text=texts[-1] if texts else "")]


def approval_input(params: JsonDict) -> JsonDict:
	""" What an approval shows the user: the command, or the reason of a change to files. """
	return {key: params[key] for key in ("command", "reason", "grantRoot") if params.get(key)}

