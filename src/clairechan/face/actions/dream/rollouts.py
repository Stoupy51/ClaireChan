""" What the dream reads of the Codex sessions' rollouts, in the digest format of `transcripts`. """
# Imports
from pathlib import Path
from typing import assert_never, dataclass_transform

import msgspec

from clairechan.face.actions.dream.memory import HOME
from clairechan.face.actions.dream.transcripts import ARGUMENT_CHARS, ERROR_CHARS, TEXT_CHARS, Digest, whole_lines

# Constants
SESSIONS: Path = Path.home() / ".codex" / "sessions"
""" Where Codex writes the rollout of each thread, in `YYYY/MM/DD/rollout-*.jsonl` of the day it started. """
GUARDIAN: dict[str, object] = {"subagent": {"other": "guardian"}}
""" The source of a thread that reviews one action for the auto-review, which holds no request of the user. """
OUTCOMES: dict[str, str] = {"failed": "ERROR", "declined": "DECLINED"}
""" The line a tool call that did not work adds, by its status. """


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class Item(msgspec.Struct, frozen=True, tag_field="type", kw_only=True):
	""" A step of a turn, written once it is complete. """


class Text(msgspec.Struct, frozen=True):
	text: str = ""
	""" Empty for a picture. """


class UserMessage(Item, tag="UserMessage"):
	content: list[Text]


class AgentMessage(Item, tag="AgentMessage"):
	content: list[Text]


class CommandExecution(Item, tag="CommandExecution"):
	command: list[str]
	""" The shell and its arguments, the script last. """
	status: str
	aggregated_output: str = ""


class FileChange(Item, tag="FileChange"):
	changes: dict[str, object]
	""" The patch of each file, by its path. """
	status: str
	stderr: str = ""


class Failure(msgspec.Struct, frozen=True):
	message: str


class McpToolCall(Item, tag="McpToolCall"):
	server: str
	tool: str
	arguments: dict[str, object]
	status: str
	error: Failure | None = None


class Extension(Item, tag="Extension"):
	kind: str
	""" Such as `web.search`. """
	query: str = ""


class ImageView(Item, tag="ImageView"):
	path: str


type Step = UserMessage | AgentMessage | CommandExecution | FileChange | McpToolCall | Extension | ImageView


class Completed(msgspec.Struct, frozen=True):
	item: Step


class Event(msgspec.Struct, frozen=True):
	timestamp: str
	payload: Completed


class Meta(msgspec.Struct, frozen=True):
	id: str
	cwd: str
	source: str | dict[str, object] = ""
	""" What started the thread: `vscode` for an app such as ClaireChan, `exec`, or a sub-agent of another thread. """


class Start(msgspec.Struct, frozen=True):
	payload: Meta


class Named(msgspec.Struct, frozen=True):
	id: str
	thread_name: str


# Functions
def read_rollout(path: Path, start: int) -> Digest:
	""" What a Codex rollout tells from a byte on, as `whole_lines` reads it, nothing for a review or the dream's own. """
	begin, whole = whole_lines(path, start)
	with path.open("rb") as file:
		meta = msgspec.json.decode(file.readline(), type=Start).payload
	told = [] if meta.source == GUARDIAN or Path(meta.cwd) == HOME else [
		(event, lines) for line in whole.splitlines() if (event := completed(line)) and (lines := step_lines(event.payload.item))
	]
	if not told:
		return Digest(path, begin, end=begin + len(whole), header="", lines=[])

	header = (
		f"## Session {meta.id}: {titles().get(meta.id, '')}\nEngine: Codex (ChatGPT)\n"
		f"Project: {meta.cwd}\nFrom {told[0][0].timestamp} to {told[-1][0].timestamp}"
	)
	return Digest(path, begin, end=begin + len(whole), header=header, lines=[line for _, lines in told for line in lines])


def completed(line: bytes) -> Event | None:
	""" The step a line of a rollout completes, None for the other lines and for a step the digest leaves out:
	the model's reasoning, a compaction, or a kind of step of a later Codex.

	>>> completed(b'{"timestamp": "T", "payload": {"type": "item_completed", "item": {"type": "Reasoning"}}}')
	>>> completed(b'{"timestamp": "T", "payload": {"type": "item_completed", "item": {"type": "ImageView", "path": "a.png"}}}')
	Event(timestamp='T', payload=Completed(item=ImageView(path='a.png')))
	"""
	if b'"item_completed"' not in line:
		return None
	try:
		return msgspec.json.decode(line, type=Event)
	except msgspec.ValidationError:
		return None


def step_lines(step: Step) -> list[str]:
	""" The lines a step adds to a digest, with the speakers and tags of `transcripts.digest_lines`.

	>>> step_lines(UserMessage(content=[Text("Lance les tests"), Text()]))
	['USER: Lance les tests']
	>>> step_lines(CommandExecution(command=["powershell.exe", "-Command", "uv run pytest"], status="failed", aggregated_output="1 x"))
	['TOOL shell: uv run pytest', 'ERROR: 1 x']
	>>> step_lines(McpToolCall(server="clairechan", tool="screenshot", arguments={"screen": 1}, status="completed"))
	['TOOL mcp__clairechan__screenshot: ']
	"""
	match step:
		case UserMessage():
			return [f"USER: {block.text[:TEXT_CHARS['USER']]}" for block in step.content if block.text]
		case AgentMessage():
			return [f"CODEX: {block.text[:TEXT_CHARS['CODEX']]}" for block in step.content if block.text]
		case CommandExecution():
			return [f"TOOL shell: {step.command[-1][:ARGUMENT_CHARS]}", *outcome(step.status, step.aggregated_output)]
		case FileChange():
			return [f"TOOL apply_patch: {', '.join(step.changes)[:ARGUMENT_CHARS]}", *outcome(step.status, step.stderr)]
		case McpToolCall():
			argument = next((value for value in step.arguments.values() if isinstance(value, str)), "")
			error = step.error.message if step.error else ""
			return [f"TOOL mcp__{step.server}__{step.tool}: {argument[:ARGUMENT_CHARS]}", *outcome(step.status, error)]
		case Extension():
			return [f"TOOL {step.kind}: {step.query[:ARGUMENT_CHARS]}"]
		case ImageView():
			return [f"TOOL view_image: {step.path[:ARGUMENT_CHARS]}"]
		case _:
			assert_never(step)


def outcome(status: str, detail: str) -> list[str]:
	return [f"{OUTCOMES[status]}: {detail[:ERROR_CHARS]}"] if status in OUTCOMES else []


def titles() -> dict[str, str]:
	""" The name of each Codex thread that has one, by its id, the last name it was given winning. """
	index = SESSIONS.parent / "session_index.jsonl"
	if not index.exists():
		return {}
	return {named.id: named.thread_name for named in msgspec.json.Decoder(Named).decode_lines(index.read_bytes())}

