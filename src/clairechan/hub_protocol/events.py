""" What a conversation's agent tells the hub of its turns, the same from a runner and from the PC app's core:
the tools it uses, shortened, where it works, and what a turn used. """
# Imports
import base64
import json
import subprocess
import time
from collections.abc import Mapping, Sequence
from pathlib import Path

import msgspec
import stouputils as stp

from clairechan.claude_code import HOME, edits, stream, usage
from clairechan.conversations.permission import detail_of
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.session_messages import SENDERS
from clairechan.paths import CAPTURES

# Constants
STOPPED: str = "Stopped."
""" What the hub shows of a turn stopped from a device. """
BRANCH_S: float = 5.0
""" Seconds git has to tell the branch of a folder. """
INPUT_CHARS: int = 300
""" The most of a tool's input told to the hub, which only shows what the tool works on. """
PICTURES: str = "(pictures: "
""" What precedes the files of its pictures at the end of a prompt typed into a terminal. """


# Functions
def with_pictures(prompt: str, images: Sequence[stream.Image]) -> str:
	""" The prompt followed by the paths of its pictures, for a terminal, which takes text only.

	They are saved in `CAPTURES`, a folder her sessions read without asking.
	"""
	paths: list[str] = []
	for media_type, data in images:
		path = CAPTURES / f"pasted-{time.time_ns()}.{media_type.rpartition('/')[2]}"
		path.write_bytes(base64.b64decode(data))
		paths.append(str(path))
	return f"{prompt} {PICTURES}{', '.join(paths)})".lstrip() if paths else prompt


def shortened(tool_input: dict[str, object]) -> dict[str, object]:
	""" A tool's input with its long values cut, as the hub only shows what the tool works on.

	>>> shortened({"file_path": "a.py", "content": "x" * 400})["content"][-5:]
	'xx...'
	"""
	return {
		key: value if len(json.dumps(value)) <= INPUT_CHARS else str(value)[:INPUT_CHARS] + "..." for key, value in tool_input.items()
	}


def tool_of(tool: str, tool_input: Mapping[str, object], use: str | msgspec.UnsetType = msgspec.UNSET) -> to_hub.Tool:
	""" A tool call as the hub keeps it: its input shortened, but for a message to another session, which the hub lists whole,
	and the lines it adds and removes when it writes a file.

	>>> tool_of("Edit", {"file_path": "a.py", "old_string": "a", "new_string": "b\\nc"}, "t1")
	Tool(tool='Edit', input={'file_path': 'a.py', 'old_string': 'a', 'new_string': 'b\\nc'}, use='t1', added=2, removed=1)
	>>> len(tool_of("SendMessage", {"to": "Tests", "message": "x" * 400}).input["message"])
	400
	"""
	added, removed = edits.lines_changed(tool, tool_input)
	whole = {"message": tool_input["message"]} if tool in SENDERS and "message" in tool_input else {}
	return to_hub.Tool(tool=tool, input=shortened(dict(tool_input)) | whole, use=use, added=added, removed=removed)


def asked_of(request: str, tool: str, tool_input: Mapping[str, object]) -> to_hub.Asked:
	""" A permission request as the hub keeps it: the tool's input shortened, and the detail its devices show, secrets masked.

	>>> asked_of("r1", "Bash", {"command": "ls"}).input
	{'command': 'ls'}
	"""
	return to_hub.Asked(request=request, tool=tool, input=shortened(dict(tool_input)), detail=detail_of(tool, tool_input))


def outcome_of(result: stream.Result) -> to_hub.Result:
	""" A tool call's result as the hub keeps it, next to the call whose `use` it shares.

	>>> outcome_of(stream.Result("t1", False, "", [("image/png", "iVBO")])).images
	[Picture(type='image/png', data='iVBO', path='')]
	"""
	images = [to_runner.Picture(type=media_type, data=data) for media_type, data in result.images]
	return to_hub.Result(use=result.id, failed=result.failed, text=result.text, images=images)


def branch_of(folder: Path) -> str:
	""" The git branch checked out in the folder, empty outside a repository or on a detached head. """
	try:
		return stp.run_git_command(["branch", "--show-current"], folder, BRANCH_S)
	except (RuntimeError, OSError, subprocess.TimeoutExpired):
		return ""


def place_of(folder: Path, branch: str, model: str = "", effort: str = "") -> to_hub.Place:
	""" Where and how a conversation works, as the hub shows it above its thread: nothing for her own folder.

	>>> place_of(HOME, "").cwd
	''
	>>> place_of(Path("/projects/site"), "main", "claude-opus-5-5", "high").cwd
	'/projects/site'
	"""
	cwd = "" if folder == HOME else folder.as_posix()
	return to_hub.Place(cwd=cwd, branch=branch, model=model, effort=effort)


def usage_of(spent: usage.Spent, context: int, model: str, account: str) -> to_hub.Usage:
	""" What a turn used, as the hub keeps it: its tokens, cost and length, the size of the conversation after it,
	its model and account.

	>>> usage_of(usage.Spent(3, 40, 9000, 500, 0.02, 1500, 2), 9503, "claude-opus-5-5", "pro").cache_read
	9000
	"""
	return to_hub.Usage(
		input=spent.input, output=spent.output, cache_read=spent.cache_read, cache_write=spent.cache_write, cost=spent.cost,
		duration_ms=spent.duration_ms, steps=spent.steps, context=context, model=model, account=account,
	)


def context_of(breakdown: Mapping[str, object]) -> to_hub.Context:
	""" What fills a conversation's context, as the hub keeps it, from `usage.breakdown`'s shape.

	>>> shown = {"model": "m", "used": 900, "window": 9000, "categories": [], "mcp_tools": [], "mcp_deferred": [], "agents": []}
	>>> context_of(shown).used
	900
	"""
	return msgspec.convert(breakdown, to_hub.Context)

