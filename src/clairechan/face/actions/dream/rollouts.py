""" What the dream reads of the Codex sessions' rollouts, in the digest format of `transcripts`. """
# Imports
from pathlib import Path
from typing import assert_never, dataclass_transform

import msgspec

from clairechan.face.actions.dream.measures import CODEX, Session, Span, Tokens, typed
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
	parent_thread_id: str = ""


class Start(msgspec.Struct, frozen=True):
	payload: Meta


class Named(msgspec.Struct, frozen=True):
	id: str
	thread_name: str


class Totals(msgspec.Struct, frozen=True):
	input_tokens: int = 0
	""" Every token read, those of `cached_input_tokens` included. """
	cached_input_tokens: int = 0
	cache_write_input_tokens: int = 0
	output_tokens: int = 0
	""" The reasoning included. """


class Info(msgspec.Struct, frozen=True):
	total_token_usage: Totals
	""" What the thread used since it started, which the last count of a rollout holds whole. """


class Progress(msgspec.Struct, frozen=True):
	type: str = ""
	model: str = ""
	info: Info | None = None


class Marker(msgspec.Struct, frozen=True):
	""" A line of a rollout that counts the tokens, sets the model of a turn, or tells the user stopped it. """
	timestamp: str
	type: str
	payload: Progress

	@property
	def kind(self) -> str:
		return self.payload.type if self.type == "event_msg" else self.type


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


def measure_rollout(path: Path, begin: int, end: int) -> Session:
	""" What a Codex rollout's lines between two bytes cost and how its tasks went, a sub-agent's or a review's holding no task. """
	with path.open("rb") as file:
		meta = msgspec.json.decode(file.readline(), type=Start).payload
		file.seek(0)
		data = file.read(end)
	used = next((tokens(info) for line in reversed(data[:begin].splitlines()) if (info := count_of(line))), Tokens())

	agent = isinstance(meta.source, dict)
	spans = [Span("")]
	model = ""
	for line in data[begin:].splitlines():
		if event := completed(line):
			spans[0].start = spans[0].start or event.timestamp
			stepped(spans, event, model, agent=agent)
		elif marker := progress(line):
			spans[0].start = spans[0].start or marker.timestamp
			model = marker.payload.model or model
			spans[-1].interrupted |= marker.kind == "turn_aborted"
			if marker.kind == "token_count" and (info := marker.payload.info):
				spans[-1].reply(model, tokens(info) - used)
				used = tokens(info)
	return Session(CODEX, meta.id, meta.parent_thread_id, spans, meta.cwd)


def progress(line: bytes) -> Marker | None:
	""" The marker a line of a rollout holds, None for its other lines. """
	if not any(kind in line for kind in (b'"token_count"', b'"turn_context"', b'"turn_aborted"')):
		return None
	try:
		return msgspec.json.decode(line, type=Marker)
	except msgspec.ValidationError:
		return None


def count_of(line: bytes) -> Info | None:
	""" What the thread used up to a line of a rollout, None for a line that does not count it. """
	marker = progress(line)
	return marker.payload.info if marker and marker.kind == "token_count" else None


def tokens(info: Info) -> Tokens:
	total = info.total_token_usage
	fresh = total.input_tokens - total.cached_input_tokens
	return Tokens(total.cached_input_tokens, fresh, total.cache_write_input_tokens, total.output_tokens)


def stepped(spans: list[Span], event: Event, model: str, *, agent: bool) -> None:
	""" Counts a step: a task when the user typed it, which never happens in an agent, or a tool call. """
	match step := event.payload.item:
		case UserMessage():
			if not agent:
				typed(spans, " ".join(block.text for block in step.content).strip(), event.timestamp, model)
		case CommandExecution():
			spans[-1].call(step.command[-1], failed=step.status == "failed")
		case FileChange() | McpToolCall():
			spans[-1].call(failed=step.status == "failed")
		case Extension() | ImageView():
			spans[-1].call()
		case AgentMessage():
			pass
		case _:
			assert_never(step)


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

