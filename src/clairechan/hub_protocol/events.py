""" What a conversation's agent tells the hub of its turns, the same from a runner and from the PC app's core:
the tools it uses, shortened, where it works, and what a turn used. """
# Imports
import json
import subprocess
from collections.abc import Mapping
from pathlib import Path

import stouputils as stp

from clairechan.claude_code import HOME, stream, usage
from clairechan.conversations.permission import detail_of

# Constants
STOPPED: str = "Stopped."
""" What the hub shows of a turn stopped from a device. """
COMPACTED: str = "Conversation compacted."
""" What the hub shows of a `/compact` asked for, which ends without a reply of the model. """
BRANCH_S: float = 5.0
""" Seconds git has to tell the branch of a folder. """
INPUT_CHARS: int = 300
""" The most of a tool's input told to the hub, which only shows what the tool works on. """
PICTURES: str = "(pictures: "
""" What precedes the files of its pictures at the end of a prompt typed into a terminal. """


# Functions
def shortened(tool_input: dict[str, object]) -> dict[str, object]:
	""" A tool's input with its long values cut, as the hub only shows what the tool works on.

	>>> shortened({"file_path": "a.py", "content": "x" * 400})["content"][-5:]
	'xx...'
	"""
	return {
		key: value if len(json.dumps(value)) <= INPUT_CHARS else str(value)[:INPUT_CHARS] + "..." for key, value in tool_input.items()
	}


def asked_of(request: str, tool: str, tool_input: Mapping[str, object]) -> dict[str, object]:
	""" A permission request as the hub keeps it: the tool's input shortened, and the detail its devices show, secrets masked.

	>>> asked_of("r1", "Bash", {"command": "ls"})["detail"]["fields"][0]["preview"]
	'ls'
	"""
	return {"request": request, "tool": tool, "input": shortened(dict(tool_input)), "detail": detail_of(tool, tool_input)}


def outcome_of(result: stream.Result) -> dict[str, object]:
	""" A tool call's result as the hub keeps it, next to the call whose `use` it shares.

	>>> outcome_of(stream.Result("t1", False, "", [("image/png", "iVBO")]))
	{'use': 't1', 'failed': False, 'text': '', 'images': [{'type': 'image/png', 'data': 'iVBO'}]}
	"""
	images = [{"type": media_type, "data": data} for media_type, data in result.images]
	return {"use": result.id, "failed": result.failed, "text": result.text, "images": images}


def branch_of(folder: Path) -> str:
	""" The git branch checked out in the folder, empty outside a repository or on a detached head. """
	try:
		return stp.run_git_command(["branch", "--show-current"], folder, BRANCH_S)
	except (RuntimeError, OSError, subprocess.TimeoutExpired):
		return ""


def place_of(folder: Path, branch: str, model: str = "", effort: str = "") -> dict[str, object]:
	""" Where and how a conversation works, as the hub shows it above its thread: nothing for her own folder.

	>>> place_of(HOME, "")
	{'cwd': '', 'branch': '', 'model': '', 'effort': ''}
	>>> place_of(Path("/projects/site"), "main", "claude-opus-5-5", "high")
	{'cwd': '/projects/site', 'branch': 'main', 'model': 'claude-opus-5-5', 'effort': 'high'}
	"""
	return {"cwd": "" if folder == HOME else folder.as_posix(), "branch": branch, "model": model, "effort": effort}


def usage_of(spent: usage.Spent, context: int, model: str, account: str) -> dict[str, object]:
	""" What a turn used, as the hub keeps it: its tokens, cost and length, the size of the conversation after it,
	its model and account.

	>>> usage_of(usage.Spent(3, 40, 9000, 500, 0.02, 1500, 2), 9503, "claude-opus-5-5", "pro")["cache_read"]
	9000
	"""
	return {
		"input": spent.input, "output": spent.output, "cache_read": spent.cache_read, "cache_write": spent.cache_write,
		"cost": spent.cost, "duration_ms": spent.duration_ms, "steps": spent.steps, "context": context,
		"model": model, "account": account,
	}

