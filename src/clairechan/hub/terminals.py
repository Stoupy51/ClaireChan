""" The sessions `claire` runs in a terminal, followed by their hooks. """
# Imports
import time
from collections.abc import Callable
from typing import TYPE_CHECKING

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection
from stouputils.typing import JsonDict

from clairechan.claude_code import hooks
from clairechan.conversations.registry import title_of
from clairechan.hub import runners, security
from clairechan.hub.store import Conversation, Device
from clairechan.hub_protocol.events import STOPPED, outcome_of, shortened

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
TERMINAL: str = "-terminal"
""" The end of the name of a terminal's device, such as `pc-terminal`, the rest being its machine. """
HOOK_BYTES: int = 16_000_000
""" The largest hook of a terminal session read, which holds a whole tool input, such as a file written. """


# Functions
async def told_result(hub: Hub, machine: str, session: str, event: JsonDict) -> bool:
	""" Passes on what a terminal session's tool call gave, as a runner tells it, and says whether the hook told one. """
	result = hooks.result_of(event) if session else None
	if result:
		await runners.on_event(hub, machine, {"conversation": session, "type": "result", **outcome_of(result)})
	return result is not None


async def on_hook(hub: Hub, machine: str, event: JsonDict) -> JsonDict:
	""" Follows a session started in a terminal of `machine` by `claire`: listed as held there, its turns shown live.
	Answers an order to stop once the phone stopped its turn, which `claire` turns into what its hook prints to Claude Code.

	Raises:
		PermissionError: The session is a conversation another machine holds.
	"""
	session, hook = str(event.get("session_id", "")), event.get("hook_event_name")
	held = hub.store.conversation(session) if session else None
	if held and held.runner not in ("", machine):
		raise PermissionError(session)
	if session in hub.stopping and hook in ("PreToolUse", "PostToolUse"):
		hub.stopping.discard(session)
		await runners.on_event(hub, machine, {"conversation": session, "type": "failed", "text": STOPPED})
		return {"continue": False, "stopReason": "Stopped from the phone."}

	if await told_result(hub, machine, session, event):
		return {}
	if not session or hook not in ("UserPromptSubmit", "PreToolUse", "Stop"):
		return {}
	if hook in ("UserPromptSubmit", "Stop"):
		hub.stopping.discard(session)

	conversation = hub.store.conversation(session)
	if hook == "UserPromptSubmit" or conversation is None:
		title = title_of(str(event.get("prompt", "")))
		conversation = conversation or Conversation(session, title=title, session=session, cwd=str(event.get("cwd", "")))
		conversation.runner, conversation.updated = machine, time.time()
		conversation.pinned = machine == "server"
		hub.store.save(conversation)
		await hub.broadcast({"kind": "conversation", **conversation.public()})

	await runners.on_event(hub, machine, {"conversation": session, **terminal_step(event)})
	if hook == "Stop":
		await hub.copying.terminal_turn_ended(session)
	return {}


def terminal_step(event: JsonDict) -> JsonDict:
	""" What a terminal session's `UserPromptSubmit`, `PreToolUse` or `Stop` hook tells, as a runner's event.

	>>> terminal_step({"hook_event_name": "Stop", "last_assistant_message": "Fait."})
	{'type': 'reply', 'text': 'Fait.'}
	"""
	match event.get("hook_event_name"):
		case "UserPromptSubmit":
			return {"type": "prompt", "text": event.get("prompt", "")}
		case "PreToolUse":
			tool_input = shortened(event.get("tool_input") or {})
			return {"type": "tool", "tool": event.get("tool_name", ""), "input": tool_input, "use": str(event.get("tool_use_id", ""))}
		case _:
			return {"type": "reply", "text": event.get("last_assistant_message") or ""}


def machine_of(device: Device) -> str:
	""" The machine of a terminal's device, named after it: `pc-terminal` posts the hooks of the PC's sessions.

	>>> machine_of(Device(1, "pc-terminal", "terminal")), machine_of(Device(2, "wsl-terminal", "terminal"))
	('pc', 'wsl')
	"""
	return device.name.removesuffix(TERMINAL)


async def hook_answer(hub: Hub, device: Device | None, request: Request, named: str = "") -> Response:
	""" The answer to a hook of a terminal's sessions, on the machine its device is named after, which a path may only repeat:
	200 with the order to stop the turn, 204 for nothing, 403 for another machine or a conversation another machine holds. """
	if device is None:
		return JSONResponse({"error": "unauthorized"}, status_code=401)
	machine = machine_of(device)
	if named and named != machine:
		return JSONResponse({"error": f"this token posts for {machine}"}, status_code=403)

	event = await security.json_of(request, HOOK_BYTES)
	if isinstance(event, Response):
		return event
	try:
		answer = await on_hook(hub, machine, event)
	except PermissionError:
		return JSONResponse({"error": "another machine holds this conversation"}, status_code=403)
	return JSONResponse(answer) if answer else Response(status_code=204)


def add_terminals(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" What a terminal's token gives the hub: the hooks of its `claire` sessions. """

	@app.post("/api/hook")
	async def terminal_hook(request: Request) -> Response:
		return await hook_answer(hub, authorize(request, "terminal"), request)

	@app.post("/api/hook/{machine}")
	async def named_terminal_hook(machine: str, request: Request) -> Response:
		return await hook_answer(hub, authorize(request, "terminal"), request, machine)

