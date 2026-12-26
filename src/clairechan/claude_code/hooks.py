""" The events Claude Code posts to the app's `type: "http"` hooks, decoded once into one frozen `Struct` each with the fields the app
reads, and what the app answers to them.

The hooks are declared in the file given to `--settings`.
`SessionStart` takes only `command` and `mcp_tool` hooks, so it is not followed.
A typed `/compact` posts `PreCompact` and `PostCompact` with `trigger: manual`, but no `UserPromptSubmit`.
It also posts a `SubagentStop` with no `SubagentStart`, for the agent that summarizes.
Claude Code also compacts by itself during a turn, with `trigger: auto`.
"""
# Imports
import json
import threading
from collections.abc import Sequence
from pathlib import Path
from typing import ClassVar, Literal, dataclass_transform, get_args, override

import msgspec
import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.claude_code import peers, unwrap_pastes
from clairechan.claude_code.stream import ERROR_CHARS, Result, pictures
from clairechan.paths import APP_DATA

# Constants
SEEN: Path = APP_DATA / "hook_payloads.json"
""" The field names of the last payload of each kind of event, which no `claude` command can produce without a model call. """
PERMISSION_REQUEST: str = "PermissionRequest"
""" A tool call waits for the user's permission: posted only by the remote control mode, whose dialogs nobody sees,
its reply being the user's spoken answer. """
SOMETIMES_ABSENT: frozenset[str] = frozenset({"request", "spoken", "agent_id", "last_assistant_message"})
""" The fields a payload may lack whatever Claude Code's version: `request` and `spoken`, which the app sets itself,
`agent_id`, sent only for a tool call of one of the session's agents, and the last message of a turn that wrote none. """
RECORDING: threading.Lock = threading.Lock()
""" Held while `SEEN` is read and written, as the hook server records from one thread per request. """


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class HookEvent(msgspec.Struct, frozen=True, tag_field="hook_event_name", kw_only=True):
	""" What every hook's payload holds. """
	session_id: str
	transcript_path: str
	cwd: str = ""


class UserPromptSubmit(HookEvent, tag="UserPromptSubmit"):
	""" The user sent a prompt, or Claude Code started a turn of its own. """
	prompt: str


class ToolEvent(HookEvent):
	""" What the hooks of a tool call hold. """
	tool_name: str
	tool_input: JsonDict
	""" The tool's input, in the format of each tool. """


class PreToolUse(ToolEvent, tag="PreToolUse"):
	""" A tool call is about to run. """
	tool_use_id: str = ""
	agent_id: str = ""
	""" The agent of the session that makes the call, empty for the session's own. """


class PostToolUse(ToolEvent, tag="PostToolUse"):
	""" A tool call ended. """
	tool_use_id: str = ""
	tool_response: object = None
	""" What the tool returned, in the format of each tool. """


class PostToolUseFailure(HookEvent, tag="PostToolUseFailure"):
	""" A tool call failed. """
	tool_use_id: str = ""
	error: str = ""


class MessageDisplay(HookEvent, tag="MessageDisplay"):
	""" A piece of the text Claude is writing, the `final` one ending its message. """
	message_id: str
	delta: str
	final: bool


class SubagentStart(HookEvent, tag="SubagentStart"):
	""" An agent of the session started. """
	agent_id: str


class SubagentStop(HookEvent, tag="SubagentStop"):
	""" An agent of the session ended. """
	agent_id: str


class TurnEnd(HookEvent):
	""" What the hooks that end a turn hold: `text` is its last message, or the error that ended it when it `failed`. """
	failed: ClassVar[bool]

	@property
	def text(self) -> str:
		raise NotImplementedError


class Stop(TurnEnd, tag="Stop"):
	""" A turn ended, with the text of its last message, which one that ended without a word lacks. """
	last_assistant_message: str | None = None
	spoken: str | msgspec.UnsetType = msgspec.UNSET
	background_tasks: Sequence[object] = []
	""" The commands and agents that run on in the background. """
	session_crons: Sequence[object] = []
	""" The prompts the session scheduled for itself. """
	failed: ClassVar[bool] = False

	@property
	@override
	def text(self) -> str:
		return self.last_assistant_message or ""

	@property
	def pending(self) -> str:
		""" As `Conversation.pending` keeps it. """
		return "prompts" if self.session_crons else "tasks" if self.background_tasks else ""


class StopFailure(TurnEnd, tag="StopFailure"):
	""" A turn ended on an error, such as `rate_limit`. """
	error: str
	last_assistant_message: str | None = None
	""" The error as the conversation shows it, such as when a plan's limit resets. """
	failed: ClassVar[bool] = True

	@property
	@override
	def text(self) -> str:
		return self.error


class PreCompact(HookEvent, tag="PreCompact"):
	""" The conversation is about to be compacted, by hand (`manual`) or by Claude Code itself (`auto`). """
	trigger: str


class PostCompact(HookEvent, tag="PostCompact"):
	""" The conversation was compacted. """
	trigger: str


class PermissionRequest(ToolEvent, tag=PERMISSION_REQUEST):
	""" A tool call waits for the user's permission. """
	request: str = ""
	""" The id the app gives the request, which Claude Code does not send. """
	agent_id: str = ""


class Named(msgspec.Struct):
	""" The name an event says it has, to say which one is dropped. """
	hook_event_name: str = ""


# Constants
Event = (
	UserPromptSubmit | PreToolUse | PostToolUse | PostToolUseFailure | MessageDisplay | SubagentStart | SubagentStop | Stop
	| StopFailure | PreCompact | PostCompact | PermissionRequest
)
""" Every event the app follows. """
KINDS: dict[str, type[HookEvent]] = {str(kind.__struct_config__.tag): kind for kind in get_args(Event)}
""" The class of each event, by the name Claude Code gives it. """
EVENTS: tuple[str, ...] = tuple(name for name in KINDS if name != PERMISSION_REQUEST)
""" The events every session's hooks post, which the remote control mode adds `PermissionRequest` to. """
DECODER: msgspec.json.Decoder[Event] = msgspec.json.Decoder(Event)


# Functions
def decode(body: bytes) -> Event:
	""" A hook's payload, which keeps the fields the app reads and ignores the others.

	The prompt of a `UserPromptSubmit` comes as the text the user sent, without the paste blocks Claude Code wraps around it.

	Raises:
		msgspec.DecodeError: The payload is no JSON, an event the app does not follow or one that lacks a field it needs.

	>>> decode(b'{"hook_event_name": "PreCompact", "session_id": "a", "transcript_path": "b", "trigger": "auto", "new": 1}')
	PreCompact(trigger='auto', session_id='a', transcript_path='b', cwd='')
	"""
	event = DECODER.decode(body)
	if not isinstance(event, UserPromptSubmit):
		return event
	return msgspec.structs.replace(event, prompt=unwrap_pastes(event.prompt))


def name_of(body: bytes) -> str | None:
	""" The name of the event a payload says it is, empty when it says none, None when it is no JSON object.

	>>> name_of(b'{"hook_event_name": "Notification"}'), name_of(b"{}"), name_of(b"[1]")
	('Notification', '', None)
	"""
	try:
		return msgspec.json.decode(body, type=Named).hook_event_name
	except msgspec.DecodeError:
		return None


def record(body: bytes) -> None:
	""" Keeps the field names of the last payload of each kind, which `broken_payloads` checks. """
	if not (name := name_of(body)):
		return
	fields: list[str] = list(json.loads(body))
	with RECORDING:
		seen: dict[str, list[str]] = json.loads(SEEN.read_text(encoding="utf-8")) if SEEN.exists() else {}
		if seen.get(name) != fields:
			seen[name] = fields
			with stp.super_open(SEEN, "w") as file:
				file.write(json.dumps(seen))


def broken_payloads() -> str | None:
	""" What the app reads of the payloads recorded that one does not have, None when they have it all. """
	seen: dict[str, list[str]] = json.loads(SEEN.read_text(encoding="utf-8")) if SEEN.exists() else {}
	for name, fields in seen.items():
		if missing := missing_fields(dict.fromkeys(fields) | {"hook_event_name": name}):
			return f"{name} has no {missing[0]}"
	return None


def missing_fields(event: JsonDict) -> list[str]:
	""" The fields the app reads that a payload does not have, defaults included: the app goes on without one,
	but its absence means Claude Code's format changed.

	>>> missing_fields({"hook_event_name": "PreCompact", "session_id": "a", "transcript_path": "b", "cwd": "c"})
	['trigger']
	"""
	kind = KINDS.get(event.get("hook_event_name", ""), HookEvent)
	return [field.encode_name for field in msgspec.structs.fields(kind) if field.encode_name not in {*event, *SOMETIMES_ABSENT}]


def result_of(event: PostToolUse | PostToolUseFailure) -> Result | None:
	""" What a tool call's hook tells the hub of its result, as a session in stream-json does: its error when it failed,
	the pictures it returned, None for neither.

	>>> result_of(PostToolUseFailure(session_id="s", transcript_path="", tool_use_id="t1", error="Exit code 1"))
	Result(id='t1', failed=True, text='Exit code 1', images=[])
	>>> result_of(PostToolUse(session_id="s", transcript_path="", tool_name="Bash", tool_input={}, tool_use_id="t2")) is None
	True
	"""
	match event:
		case PostToolUseFailure(tool_use_id=use, error=error):
			return Result(use, failed=True, text=error[:ERROR_CHARS], images=[])
		case PostToolUse(tool_use_id=use, tool_response=response):
			images, refused = pictures(response), peers.refusal(response)
			return Result(use, failed=bool(refused), text=refused, images=images) if images or refused else None


def tool_decision(decision: Literal["ask", "deny"], reason: str) -> bytes:
	""" The reply to a `PreToolUse` hook that has Claude Code ask the user before the tool runs, or refuse it.
	The model reads the reason of a refusal.

	>>> tool_decision("ask", "Sends mail.")
	b'{"hookSpecificOutput": {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": "Sends mail."}}'
	"""
	output = {"hookEventName": "PreToolUse", "permissionDecision": decision, "permissionDecisionReason": reason}
	return json.dumps({"hookSpecificOutput": output}).encode()


def permission_decision(*, allowed: bool | None, reason: str, tool_input: JsonDict) -> bytes:
	""" The reply to a `PermissionRequest` hook: the user's decision, or nothing so that Claude Code's own dialog stays as it is.
	An allowed tool runs with `tool_input`, which carries the answers to a question.

	>>> permission_decision(allowed=None, reason="", tool_input={})
	b'{}'
	>>> permission_decision(allowed=False, reason="No.", tool_input={})
	b'{"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "deny", "message": "No."}}}'
	>>> permission_decision(allowed=True, reason="", tool_input={"a": 1})
	b'{"hookSpecificOutput": {"hookEventName": "PermissionRequest", "decision": {"behavior": "allow", "updatedInput": {"a": 1}}}}'
	"""
	if allowed is None:
		return b"{}"
	decision = {"behavior": "allow", "updatedInput": tool_input} if allowed else {"behavior": "deny", "message": reason}
	return json.dumps({"hookSpecificOutput": {"hookEventName": PERMISSION_REQUEST, "decision": decision}}).encode()


def stop_order(reason: str) -> bytes:
	""" The reply to a hook that has Claude Code stop the turn, whose reason it shows.

	>>> stop_order("Stopped from the phone.")
	b'{"continue":false,"stopReason":"Stopped from the phone."}'
	"""
	return json.dumps({"continue": False, "stopReason": reason}, separators=(",", ":")).encode()

