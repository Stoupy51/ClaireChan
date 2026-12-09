""" The events Claude Code posts to the app's `type: "http"` hooks, and the fields of their payloads that the app reads. """
# Imports
import json
from pathlib import Path

import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.claude_code.stream import ERROR_CHARS, Result, pictures
from clairechan.config import APP_DATA

# Constants
SEEN: Path = APP_DATA / "hook_payloads.json"
""" The field names of the last payload of each kind of event, which no `claude` command can produce without a model call. """
EVENTS: tuple[str, ...] = (
	"UserPromptSubmit", "PreToolUse", "PostToolUse", "PostToolUseFailure", "MessageDisplay",
	"SubagentStart", "SubagentStop", "Stop", "StopFailure", "PreCompact", "PostCompact",
)
PERMISSION_REQUEST: str = "PermissionRequest"
""" A tool call waits for the user's permission: posted only by the remote control mode, whose dialogs nobody sees,
its reply being the user's spoken answer. """
COMMON: tuple[str, ...] = ("hook_event_name", "session_id", "transcript_path")
FIELDS: dict[str, tuple[str, ...]] = {
	"UserPromptSubmit": ("prompt",),
	"PreToolUse": ("tool_name", "tool_input", "tool_use_id"),
	"PostToolUse": ("tool_name", "tool_input", "tool_use_id", "tool_response"),
	"PostToolUseFailure": ("tool_use_id", "error"),
	"MessageDisplay": ("message_id", "delta", "final"),
	"SubagentStart": ("agent_id",),
	"SubagentStop": ("agent_id",),
	"Stop": ("last_assistant_message",),
	"StopFailure": ("error",),
	"PermissionRequest": ("tool_name", "tool_input"),
	"PreCompact": ("trigger",),
	"PostCompact": ("trigger",),
}
""" What each event's payload holds on top of `COMMON`, as the app reads it. """


# Functions
def record(event: JsonDict) -> None:
	""" Keeps the field names of the last payload of each kind, which `broken_payloads` checks. """
	seen: dict[str, list[str]] = json.loads(SEEN.read_text(encoding="utf-8")) if SEEN.exists() else {}
	if seen.get(event["hook_event_name"]) != list(event):
		seen[event["hook_event_name"]] = list(event)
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
	""" The fields the app reads that a payload does not have.

	>>> missing_fields({"hook_event_name": "PreCompact", "session_id": "a", "transcript_path": "b"})
	['trigger']
	"""
	return [field for field in COMMON + FIELDS.get(event.get("hook_event_name", ""), ()) if field not in event]


def result_of(event: JsonDict) -> Result | None:
	""" What a tool call's hook tells the hub of its result, as a session in stream-json does: its error when it failed,
	the pictures it returned, None for neither.

	>>> result_of({"hook_event_name": "PostToolUseFailure", "tool_use_id": "t1", "error": "Exit code 1"})
	Result(id='t1', failed=True, text='Exit code 1', images=[])
	>>> result_of({"hook_event_name": "PostToolUse", "tool_use_id": "t2", "tool_response": {"stdout": "ok"}}) is None
	True
	"""
	use = str(event.get("tool_use_id") or "")
	if event["hook_event_name"] == "PostToolUseFailure":
		return Result(use, failed=True, text=str(event.get("error") or "")[:ERROR_CHARS], images=[])
	images = pictures(event.get("tool_response")) if event["hook_event_name"] == "PostToolUse" else []
	return Result(use, failed=False, text="", images=images) if images else None


def permission_decision(allowed: bool | None, reason: str, tool_input: JsonDict) -> bytes:
	""" The reply to a `PermissionRequest` hook: the user's decision, or nothing so that Claude Code's own dialog stays as it is.
	An allowed tool runs with `tool_input`, which carries the answers to a question.

	>>> permission_decision(None, "", {})
	b'{}'
	>>> json.loads(permission_decision(False, "No.", {}))["hookSpecificOutput"]["decision"]
	{'behavior': 'deny', 'message': 'No.'}
	>>> json.loads(permission_decision(True, "", {"command": "ls"}))["hookSpecificOutput"]["decision"]
	{'behavior': 'allow', 'updatedInput': {'command': 'ls'}}
	"""
	if allowed is None:
		return b"{}"
	decision = {"behavior": "allow", "updatedInput": tool_input} if allowed else {"behavior": "deny", "message": reason}
	return json.dumps({"hookSpecificOutput": {"hookEventName": PERMISSION_REQUEST, "decision": decision}}).encode()

