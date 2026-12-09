""" The sessions `claire` runs in a terminal, followed by their hooks. """
# Imports
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, assert_never

import msgspec
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.claude_code import hooks
from clairechan.conversations.registry import title_of
from clairechan.hub import runners, security
from clairechan.hub.store import Conversation, Device
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import STOPPED, outcome_of, shortened

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
TERMINAL: str = "-terminal"
""" The end of the name of a terminal's device, such as `pc-terminal`, the rest being its machine. """
HOOK_BYTES: int = 16_000_000
""" The largest hook of a terminal session read, which holds a whole tool input, such as a file written. """


# Functions
async def on_hook(hub: Hub, machine: str, event: hooks.Event) -> bytes:
	""" Follows a session started in a terminal of `machine` by `claire`: listed as held there, its turns shown live.
	Answers an order to stop once the phone stopped its turn, which `claire` turns into what its hook prints to Claude Code,
	and nothing, empty, for the others.

	Raises:
		PermissionError: The session is a conversation another machine holds.
	"""
	session = event.session_id
	held = hub.store.conversation(session) if session else None
	if held and held.runner not in ("", machine):
		raise PermissionError(session)

	match event:
		case hooks.PreToolUse() | hooks.PostToolUse() if session in hub.stopping:
			hub.stopping.discard(session)
			await runners.on_event(hub, machine, to_hub.Failed(conversation=session, text=STOPPED))
			return hooks.stop_order("Stopped from the phone.")
		case hooks.PostToolUse() | hooks.PostToolUseFailure():
			if session and (result := hooks.result_of(event)):
				await runners.on_event(hub, machine, outcome_of(session, result))
			return b""
		case hooks.UserPromptSubmit(prompt=prompt):
			hub.stopping.discard(session)
			title = title_of(prompt)
		case hooks.Stop():
			hub.stopping.discard(session)
			title = ""
		case hooks.PreToolUse():
			title = ""
		case _:
			# A terminal's session shows its prompts, tool calls, results and replies
			return b""

	if not session:
		return b""

	conversation = hub.store.conversation(session)
	if isinstance(event, hooks.UserPromptSubmit) or conversation is None:
		conversation = conversation or Conversation(session, title=title, session=session, cwd=event.cwd)
		conversation.runner, conversation.updated = machine, time.time()
		conversation.pinned = machine == "server"
		hub.store.save(conversation)
		await hub.broadcast({"kind": "conversation", **conversation.public()})

	await runners.on_event(hub, machine, terminal_step(session, event))
	if isinstance(event, hooks.Stop):
		await hub.copying.terminal_turn_ended(session)
	return b""


def terminal_step(
	conversation: str, event: hooks.UserPromptSubmit | hooks.PreToolUse | hooks.Stop,
) -> to_hub.Prompt | to_hub.Tool | to_hub.Reply:
	""" What a terminal session's `UserPromptSubmit`, `PreToolUse` or `Stop` hook tells, as a runner's event.

	>>> terminal_step("s", hooks.Stop(session_id="s", transcript_path="", last_assistant_message="Fait."))
	Reply(text='Fait.', kind='event', conversation='s')
	"""
	match event:
		case hooks.UserPromptSubmit(prompt=prompt):
			return to_hub.Prompt(conversation=conversation, text=prompt)
		case hooks.PreToolUse(tool_name=tool, tool_input=tool_input, tool_use_id=use):
			return to_hub.Tool(conversation=conversation, tool=tool, input=shortened(tool_input), use=use)
		case hooks.Stop(last_assistant_message=text):
			return to_hub.Reply(conversation=conversation, text=text or "")
		case _:
			assert_never(event)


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

	body = await security.body_of(request, HOOK_BYTES)
	if body is None:
		return JSONResponse({"error": "too long"}, status_code=413)
	try:
		event = hooks.decode(body)
	except msgspec.DecodeError as error:
		if (name := hooks.name_of(body)) is None:
			return JSONResponse({"error": "not a JSON object"}, status_code=400)
		LOG.warning("Dropped a %s hook of %s: %s", name or "?", machine, error)
		return Response(status_code=204)

	try:
		answer = await on_hook(hub, machine, event)
	except PermissionError:
		return JSONResponse({"error": "another machine holds this conversation"}, status_code=403)
	return Response(answer, media_type="application/json") if answer else Response(status_code=204)


def add_terminals(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" What a terminal's token gives the hub: the hooks of its `claire` sessions. """

	@app.post("/api/hook")
	async def terminal_hook(request: Request) -> Response:
		return await hook_answer(hub, authorize(request, "terminal"), request)

	@app.post("/api/hook/{machine}")
	async def named_terminal_hook(machine: str, request: Request) -> Response:
		return await hook_answer(hub, authorize(request, "terminal"), request, machine)

