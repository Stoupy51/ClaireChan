""" What a `PermissionRequest` hook waits for: the thread of the hook server blocks on the answer, which the Qt thread gives it. """
# Imports
import contextlib
import secrets
from concurrent.futures import Future, InvalidStateError

import msgspec
from PySide6.QtCore import SignalInstance

from clairechan.app.sessions.session import REFUSED
from clairechan.claude_code import hooks
from clairechan.conversations.permission import refusal

# Constants
WAITING: dict[str, Future[bytes]] = {}
""" The permission requests whose hook waits for the user's answer, by the id `settle` takes. """


# Functions
def wait_for_answer(relay: SignalInstance, conversation_id: str, event: hooks.PermissionRequest) -> bytes:
	""" Relays a permission request with the id `settle` takes, and waits for what the session gives it to Claude Code:
	the user's answer, or the leave to Claude Code's own dialog. """
	request = secrets.token_hex(8)
	answer: Future[bytes] = Future()
	WAITING[request] = answer
	relay.emit(conversation_id, msgspec.structs.replace(event, request=request))
	try:
		return answer.result()
	finally:
		WAITING.pop(request, None)


def settle(request: str, tool_input: dict[str, object], *, allowed: bool | None) -> None:
	""" Gives a permission request's hook the user's answer: allowed with `tool_input`, refused, or None to leave
	Claude Code's dialog as it is. """
	if answer := WAITING.pop(request, None):
		with contextlib.suppress(InvalidStateError):
			answer.set_result(hooks.permission_decision(allowed=allowed, reason=refusal(tool_input, REFUSED), tool_input=tool_input))

