""" What Claude Code reports of a turn's cost and context: the tokens it used, what they would cost, and what fills its window. """
# Imports
import json
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

import msgspec
from stouputils.typing import JsonDict

from clairechan.claude_code.transcripts import context_size, replies

# Constants
USAGE_KINDS: tuple[str, ...] = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
PRICES: dict[str, tuple[float, float, float, float]] = {
	"claude-fable-5-2": (8.0, 40.0, 0.20, 16.0),
	"claude-opus-5-6": (4.0, 20.0, 0.20, 8.0),
	"claude-opus-5-5": (4.0, 20.0, 0.20, 8.0),
	"claude-sonnet-5-6": (2.0, 10.0, 0.10, 4.0),
	"claude-sonnet-5-5": (2.0, 10.0, 0.10, 4.0),
	"claude-haiku-5-5": (0.10, 0.50, 0.01, 0.20),
}
""" Dollars per million tokens through the API, in the order of `USAGE_KINDS`.
A cache write costs twice the input, as Claude Code keeps its cache for an hour. A model missing here costs 0. """


# Classes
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


class Reply(msgspec.Struct, frozen=True):
	""" The model's message of a transcript line, with what it read for it. """
	usage: dict[str, object] | None = None
	model: str | None = None


class Row(msgspec.Struct, frozen=True):
	""" A line of a transcript, as far as the first step of a conversation is read from it. """
	message: Reply | None = None


@dataclass(frozen=True)
class Measured:
	""" What fills the context, as `measure` asked it, in the shape `breakdown` gives. """
	breakdown: JsonDict


# Functions
def measure(request: str) -> str:
	""" The line that asks what fills the context, answered without a model call.
	The total comes from the last step's usage and each category is counted by the token counting endpoint,
	as the local estimates of `summary` put most of the system prompt in Messages.

	>>> from clairechan.claude_code.stream import read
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


def spent(row: JsonDict) -> Spent:
	""" What the `result` line of a turn tells it used, read along with the size of each step's context.

	>>> from clairechan.claude_code.stream import read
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


def spent_in_transcript(last_turn: Iterable[JsonDict]) -> tuple[Spent, int, str, str]:
	""" What a turn used, its entries given by `transcripts.last_turn`, as the `result` line of a headless session tells it,
	with the context it ended on, the full id of its model and the effort it ran with, empty when unwritten.
	A transcript keeps no price, so the cost is what its tokens would cost through the API.

	>>> usage = {"input_tokens": 3, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 500, "output_tokens": 40}
	>>> reply = {"type": "assistant", "effort": "medium", "message": {"id": "m1", "model": "claude-opus-5-5", "usage": usage}}
	>>> again = reply | {"message": reply["message"] | {"id": "m2"}}
	>>> ended = {"type": "system", "subtype": "turn_duration", "durationMs": 1500}
	>>> prompt = {"type": "user", "message": {"content": "Et là ?"}}
	>>> spent, context, model, effort = spent_in_transcript([ended, again, again, prompt])
	>>> spent
	Spent(input=3, output=40, cache_read=9000, cache_write=500, cost=0.006612, duration_ms=1500, steps=1)
	>>> context, model, effort
	(9503, 'claude-opus-5-5', 'medium')
	"""
	# What the tools returned tells nothing of it, and holds hundreds of megabytes of screenshots
	turn = [row for row in last_turn if row["type"] != "user" and not row.get("isSidechain")][::-1]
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
	effort = next((str(row["effort"]) for row in reversed(turn) if row["type"] == "assistant" and row.get("effort")), "")
	return spent, context_size(usages[-1]) if usages else 0, model, effort


def stop_hooks_ended(last_turn: Iterable[Mapping[str, object]]) -> bool:
	""" Whether the Stop hooks of a turn, its entries given by `transcripts.last_turn`, ran to their end.
	Claude Code then writes their summary or the turn's duration after the last reply, a headless session the first only.

	>>> reply, ended = {"type": "assistant"}, {"type": "system", "subtype": "stop_hook_summary"}
	>>> stop_hooks_ended([ended, reply]), stop_hooks_ended([reply, ended]), stop_hooks_ended([])
	(True, False, False)
	"""
	ends = ("stop_hook_summary", "turn_duration")
	marks = (row for row in last_turn if row.get("subtype") in ends or row["type"] == "assistant")
	return next((row.get("subtype") in ends for row in marks), False)


def first_context(transcript: Path) -> int:
	""" What the first step of a conversation read: its system prompt, tools and memory, and its first prompt. """
	with transcript.open("rb") as file:
		for line in file:
			if b'"usage"' not in line:
				continue
			try:
				message = msgspec.json.decode(line, type=Row).message
			except msgspec.DecodeError:
				continue
			if message and message.usage is not None and message.model != "<synthetic>":
				return context_size(message.usage)
	return 0

