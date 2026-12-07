""" Plays Claude Code in stream-json for the tests: "write <file>" asks permission to write it, "ask" asks a question,
"limit" hits the account's limits,
"work" runs until it is interrupted, "junk" writes lines that are not events before its answer, other prompts are answered.

Each line it reads is echoed to the file given as its first argument, so that a test sees what the session sent,
and the options of each start to the same file with the suffix `.argv`.
"""
# Imports
import json
import sys
from pathlib import Path

# Constants
SEEN: Path = Path(sys.argv[1])
USAGE: dict[str, object] = {
	"categories": [
		{"id": "messages", "name": "Messages", "tokens": 1200, "color": "purple", "kind": "used"},
		{"id": "free_space", "name": "Free space", "tokens": 198_800, "color": "promptBorder", "kind": "free"},
	],
	"totalTokens": 1200, "maxTokens": 200_000, "percentage": 1, "model": "claude-sonnet-5-5",
	"mcpTools": [{"name": "mcp__a__b", "serverName": "a", "tokens": 90, "isLoaded": False}], "agents": [],
}
""" What it answers when asked what fills its context. """


# Functions
def write(row: dict[str, object]) -> None:
	print(json.dumps(row), flush=True)


def turn(text: str) -> None:
	write({"type": "system", "subtype": "init", "session_id": "fake"})
	if text == "limit":
		write({"type": "rate_limit_event", "rate_limit_info": {"status": "rejected", "unifiedWindows": {}}})
		write({"type": "result", "is_error": True, "result": "rate_limit", "session_id": "fake"})
		return
	if text == "work":
		return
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
		request = {"subtype": "can_use_tool", "tool_name": "AskUserQuestion", "input": {"questions": [question]}}
		write({"type": "control_request", "request_id": "r1", "request": request})
		return
	if text.startswith("write "):
		request = {"subtype": "can_use_tool", "tool_name": "Write", "input": {"file_path": text.removeprefix("write ")}}
		write({"type": "control_request", "request_id": "r1", "request": request})
		return
	limits = {"status": "allowed", "unifiedWindows": {"five_hour": {"utilization": 0.25}}}
	write({"type": "rate_limit_event", "rate_limit_info": limits})
	write({"type": "assistant", "parent_tool_use_id": None, "message": {"content": [{"type": "text", "text": f"Done: {text}"}]}})
	write({"type": "result", "is_error": False, "result": f"Done: {text}", "session_id": "fake"})


def main() -> None:
	with SEEN.with_suffix(".argv").open("a", encoding="utf-8") as starts:
		starts.write(json.dumps(sys.argv[2:]) + "\n")
	for line in sys.stdin:
		with SEEN.open("a", encoding="utf-8") as seen:
			seen.write(line)
		row = json.loads(line)
		if row["type"] == "user":
			turn(row["message"]["content"])
		elif row["type"] == "control_request" and row["request"]["subtype"] == "interrupt":
			write({"type": "result", "subtype": "error_during_execution", "is_error": True, "session_id": "fake"})
		elif row["type"] == "control_request" and row["request"]["subtype"] == "get_context_usage":
			write({"type": "control_response", "response": {"subtype": "success", "request_id": row["request_id"], "response": USAGE}})
		elif row["type"] == "control_response":
			write({"type": "result", "is_error": False, "result": "written", "session_id": "fake"})


if __name__ == "__main__":
	main()

