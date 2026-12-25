""" Plays Claude Code in stream-json for the tests: "write <file>" asks permission to write it, "ask" asks a question,
"limit" hits the account's limits, "work" runs until it is interrupted or left in the background,
"junk" writes lines that are not events before its answer, "tools" runs a command and an agent that runs a tool of its own,
"note" runs a command after some reasoning and a note to the user, "/compact" compacts, other prompts are answered.

Each line it reads is echoed to the file given as its first argument, so that a test sees what the session sent,
and the options of each start to the same file with the suffix `.argv`.

Started with a file as `--settings`, it is a session of the PC. It posts the HTTP hooks that file gives, waiting for each reply,
and keeps its transcript in the projects folder of its account.
"""
# Imports
import base64
import json
import os
import sys
import urllib.request
from pathlib import Path

# Constants
SEEN: Path = Path(sys.argv[1])
ARGV: list[str] = sys.argv[2:]
USAGE: dict[str, object] = {
	"categories": [
		{"id": "messages", "name": "Messages", "tokens": 1200, "color": "purple", "kind": "used"},
		{"id": "free_space", "name": "Free space", "tokens": 198_800, "color": "promptBorder", "kind": "free"},
	],
	"totalTokens": 1200, "maxTokens": 200_000, "percentage": 1, "model": "claude-sonnet-5-5",
	"mcpTools": [{"name": "mcp__a__b", "serverName": "a", "tokens": 90, "isLoaded": False}], "agents": [],
}
""" What it answers when asked what fills its context. """
TOKENS: dict[str, int] = {"input_tokens": 3, "output_tokens": 40, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 500}
""" What the turns that report their usage used. """
PENDING: dict[str, object] = {}
""" The tool call that waits for a permission answer. """


# Functions
def option(name: str) -> str:
	return ARGV[ARGV.index(name) + 1] if name in ARGV else ""


SESSION: str = option("--resume") or option("--session-id") or "fake"
HOOKS: dict[str, list[dict[str, list[dict[str, object]]]]] = (
	json.loads(Path(option("--settings")).read_text(encoding="utf-8"))["hooks"] if option("--settings").endswith(".json") else {}
)
TRANSCRIPT: Path | None = (
	Path(os.environ["CLAUDE_CONFIG_DIR"], "projects", "fake-project", f"{SESSION}.jsonl")
	if HOOKS and "CLAUDE_CONFIG_DIR" in os.environ else None
)


def write(row: dict[str, object]) -> None:
	print(json.dumps(row), flush=True)


def hook(name: str, **fields: object) -> None:
	""" Posts an event to each HTTP hook the settings give it. """
	payload = {"hook_event_name": name, "session_id": SESSION, "transcript_path": str(TRANSCRIPT or ""), "cwd": os.getcwd(), **fields}
	for group in HOOKS.get(name, []):
		for found in group["hooks"]:
			if found["type"] == "http":
				request = urllib.request.Request(str(found["url"]), json.dumps(payload).encode(), {"Content-Type": "application/json"})
				urllib.request.urlopen(request, timeout=float(str(found["timeout"]))).close()


def text_of(text: str, **fields: object) -> dict[str, object]:
	content = [{"type": "text", "text": text}]
	return {"type": "assistant", "parent_tool_use_id": None, "message": {"content": content, **fields}}


def finish(text: str, **fields: object) -> None:
	hook("Stop", last_assistant_message=text)
	write({"type": "result", "is_error": False, "result": text, "session_id": "fake", **fields})


def ask(tool: str, tool_input: dict[str, object]) -> None:
	""" Calls a tool and asks the user's permission for it, then goes on once `answered`. """
	PENDING.update(tool_name=tool, tool_input=tool_input)
	call = {"type": "tool_use", "id": "p1", "name": tool, "input": tool_input}
	write({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [call]}})
	hook("PreToolUse", tool_use_id="p1", **PENDING)
	request = {"subtype": "can_use_tool", "tool_name": tool, "input": tool_input}
	write({"type": "control_request", "request_id": "r1", "request": request})


def answered(*, allowed: bool) -> None:
	if allowed:
		hook("PostToolUse", tool_use_id="p1", tool_response="ok", **PENDING)
	reply = "Written." if allowed else "Not written."
	hook("Stop", last_assistant_message=reply)
	write({"type": "result", "is_error": False, "result": reply, "session_id": "fake"})


def delegate() -> None:
	""" A turn that runs a command, then hands a search to an agent whose own tool call posts its hooks. """
	limits = {"status": "allowed", "unifiedWindows": {"five_hour": {"utilization": 0.25}}}
	write({"type": "rate_limit_event", "rate_limit_info": limits})
	hook("MessageDisplay", message_id="m1", delta="I run the tests.", final=True)
	command, search = {"command": "pytest"}, {"description": "Find it", "prompt": "Look for the config."}
	calls = [
		{"type": "text", "text": "I run the tests."},
		{"type": "tool_use", "id": "t1", "name": "Bash", "input": command},
		{"type": "tool_use", "id": "t2", "name": "Agent", "input": search},
	]
	write({"type": "assistant", "parent_tool_use_id": None, "message": {"content": calls}})
	hook("PreToolUse", tool_name="Bash", tool_input=command, tool_use_id="t1")
	hook("PostToolUse", tool_name="Bash", tool_input=command, tool_use_id="t1", tool_response="ok")
	hook("PreToolUse", tool_name="Agent", tool_input=search, tool_use_id="t2")
	hook("SubagentStart", agent_id="a1", agent_type="worker")
	read = {"file_path": "config.toml"}
	hook("PreToolUse", tool_name="Read", tool_input=read, tool_use_id="t3", agent_id="a1", agent_type="worker")
	inside = [{"type": "tool_use", "id": "t3", "name": "Read", "input": read}]
	write({"type": "assistant", "parent_tool_use_id": "t2", "message": {"content": inside}})
	hook("PostToolUse", tool_name="Read", tool_input=read, tool_use_id="t3", tool_response="ok", agent_id="a1", agent_type="worker")
	hook("SubagentStop", agent_id="a1", agent_type="worker")
	hook("PostToolUse", tool_name="Agent", tool_input=search, tool_use_id="t2", tool_response="ok")
	write(text_of("The tests pass.", usage=TOKENS))
	usage = {"usage": TOKENS, "total_cost_usd": 0.02, "duration_ms": 1500, "num_turns": 2}
	finish("The tests pass.", **usage)


def note() -> None:
	""" Runs a command after some reasoning and a note to the user, which its transcript and its line hold and no hook tells. """
	content = [
		{"type": "thinking", "thinking": "I should run it.", "signature": base64.b64encode(b"\x12\x10B\x08thinking").decode()},
		{"type": "thinking", "thinking": "One command left.\n\n", "signature": base64.b64encode(b"\x12\x11B\tnarration").decode()},
		{"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "pytest"}},
	]
	call = {"tool_name": "Bash", "tool_input": {"command": "pytest"}, "tool_use_id": "t1"}
	hook("PreToolUse", **call)
	if TRANSCRIPT:
		rows = [
			{"type": "assistant", "uuid": f"u{number}", "message": {"content": [block]}, "thinkingDisplay": "summarized"}
			for number, block in enumerate(content)
		]
		TRANSCRIPT.write_text("".join(json.dumps(row) + "\n" for row in rows), encoding="utf-8")
	write({"type": "assistant", "parent_tool_use_id": None, "message": {"content": content}, "narration_block_indexes": [1]})
	hook("PostToolUse", **call, tool_response="ok")


def turn(text: str) -> None:
	write({"type": "system", "subtype": "init", "session_id": "fake"})
	if TRANSCRIPT:
		TRANSCRIPT.parent.mkdir(parents=True, exist_ok=True)
		TRANSCRIPT.touch()
	if text == "/compact":
		hook("PreCompact", trigger="manual")
		hook("PostCompact", trigger="manual")
		write({"type": "result", "is_error": False, "result": "", "session_id": "fake"})
		return
	hook("UserPromptSubmit", prompt=text)
	if text == "limit":
		write({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "unifiedWindows": {}}})
		hook("StopFailure", error="rate_limit")
		write({"type": "result", "is_error": True, "result": "rate_limit", "session_id": "fake"})
		return
	if text == "work":
		return
	if text == "tools":
		delegate()
		return
	if text == "note":
		note()
	if text == "junk":
		print("[1, 2]", flush=True)
		print("not json", flush=True)
		write({"type": "control_request", "request_id": "r0", "request": None})
	if text == "screenshot":
		calls: list[dict[str, object]] = [
			{"type": "tool_use", "id": "t1", "name": "mcp__clairechan__screenshot", "input": {}},
			{"type": "tool_use", "id": "t2", "name": "Bash", "input": {"command": "pytest"}},
		]
		shot = {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBO"}}
		results = [
			{"type": "tool_result", "tool_use_id": "t1", "content": [shot]},
			{"type": "tool_result", "tool_use_id": "t2", "is_error": True, "content": "Exit code 1"},
		]
		write({"type": "assistant", "parent_tool_use_id": None, "message": {"content": calls}})
		write({"type": "user", "parent_tool_use_id": None, "message": {"role": "user", "content": results}})
	if text == "ask":
		question = {"question": "Which color?", "header": "Color", "options": [{"label": "Red", "description": "Warm"}]}
		ask("AskUserQuestion", {"questions": [question]})
		return
	if text.startswith("write "):
		ask("Write", {"file_path": text.removeprefix("write ")})
		return
	limits = {"status": "allowed", "unifiedWindows": {"five_hour": {"utilization": 0.25}}}
	write({"type": "rate_limit_event", "rate_limit_info": limits})
	write(text_of(f"Done: {text}"))
	finish(f"Done: {text}")


def main() -> None:
	with SEEN.with_suffix(".argv").open("a", encoding="utf-8") as starts:
		starts.write(json.dumps(ARGV) + "\n")
	for line in sys.stdin:
		with SEEN.open("a", encoding="utf-8") as seen:
			seen.write(line)
		row = json.loads(line)
		if row["type"] == "user":
			turn(row["message"]["content"])
		elif row["type"] == "control_request" and row["request"]["subtype"] == "interrupt":
			write({"type": "result", "subtype": "error_during_execution", "is_error": True, "session_id": "fake"})
		elif row["type"] == "control_request" and row["request"]["subtype"] == "background_tasks":
			write({"type": "control_response", "response": {"subtype": "success", "request_id": row["request_id"], "response": {}}})
			finish("Went on.")
		elif row["type"] == "control_request" and row["request"]["subtype"] == "get_context_usage":
			write({"type": "control_response", "response": {"subtype": "success", "request_id": row["request_id"], "response": USAGE}})
		elif row["type"] == "control_response":
			answered(allowed=row["response"]["response"]["behavior"] == "allow")


if __name__ == "__main__":
	main()

