""" What a runner tells the hub, which keeps it in the conversation's history and passes it on to the clients. """
# Imports
import asyncio
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, assert_never

import msgspec
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from starlette.requests import HTTPConnection
from stouputils.typing import JsonDict

from clairechan.conversations.registry import title_of
from clairechan.hub import appearance, children, placement, queues, security, voice
from clairechan.hub.store import Conversation, Device
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
KEPT: tuple[str, ...] = ("prompt", "said", "tool", "result", "asked", "reply", "failed", "died")
""" The events of a runner the hub keeps in a conversation's history: its prompts are those it was given another way,
its results those of the tool calls that failed or returned pictures. """
HEAVY_CONTEXT: int = 350_000
""" The context, in tokens, above which the PWA suggests going on in a new conversation: each step reads it all again. """


# Functions
async def serve(hub: Hub, socket: WebSocket, name: str) -> None:
	""" Hands prompts to a runner and follows its events until it goes away. """
	await socket.accept()
	hub.runners[name] = socket
	await hub.send_runner(name, hub.listing())
	await hub.copying.connected(name)
	await hub.broadcast({"kind": "runners", "runners": sorted(hub.runners)})
	await queues.resume_queues(hub, name)
	try:
		while True:
			text = await socket.receive_text()
			try:
				message = to_hub.decode(text)
			except msgspec.DecodeError as error:
				LOG.warning("Dropped a %s message of the %s runner: %s", to_hub.kind_of(text), name, error)
				continue
			await on_message(hub, name, message)
	except WebSocketDisconnect:
		pass
	finally:
		# A handler cancelled as its connection drops still forgets the runner, and tells the clients
		leaving = asyncio.ensure_future(left(hub, name, socket))
		hub.leaving.add(leaving)
		leaving.add_done_callback(hub.leaving.discard)
		await asyncio.shield(leaving)


async def on_message(hub: Hub, name: str, message: to_hub.Frame) -> None:
	match message:
		case to_hub.Event():
			await on_event(hub, name, message)
		case to_hub.Adopt():
			await adopt(hub, name, message)
		case to_runner.Copy():
			await hub.copying.on_copy(name, message)
		case to_hub.Uncopy():
			await hub.copying.on_uncopy(name, message)
		case to_hub.Mirror():
			await hub.copying.on_mirror(name, message)
		case to_hub.Child():
			await children.on_child(hub, name, message)
		case to_hub.Located() | to_hub.Matrix() | to_hub.Appearance() | to_hub.Agents():
			if name == "pc":
				await on_pc_message(hub, message)
		case to_hub.Focus(conversation=conversation):
			hub.voice = conversation
			await hub.broadcast({"kind": "voice", "conversation": hub.voice})
		case _:
			assert_never(message)


async def on_event(hub: Hub, runner: str, event: to_hub.Events) -> None:
	""" Keeps what a runner tells of a conversation it holds, or of the turn it runs, and passes it on to the clients. """
	conversation = hub.store.conversation(event.conversation)
	if conversation is None:
		return
	match event:
		case to_hub.Prompt():
			await on_prompt(hub, runner, conversation, event)
		case _ if conversation.runner != runner and hub.busy.get(conversation.id) != runner:
			return
		case _:
			pass

	kind, fields = fields_of(event)
	match event:
		case to_hub.Session(session=session, account=account):
			conversation.session, conversation.account = session, account
			hub.store.save(conversation)
			return
		case to_hub.Usage(context=context):
			hub.store.add_usage(conversation.id, runner, event)
			heavy = context > HEAVY_CONTEXT
			await hub.broadcast({"kind": "usage", "conversation": conversation.id, "context": context, "heavy": heavy})
			return
		case to_hub.Context(used=used):
			fields["added"] = added_since(hub.contexts.get(conversation.id), used)
			hub.contexts[conversation.id] = fields
			await hub.broadcast({"kind": "context", "conversation": conversation.id, **fields})
			return
		case to_hub.Waiting(text=text, key=key):
			await queues.hold(hub, conversation.id, text, key)
			return
		case to_hub.Limits(account=account):
			hub.limits[account] = fields
		case to_hub.Result(images=images):
			fields["images"] = keep_pictures(hub, images)
		case (
			to_hub.Prompt() | to_hub.Said() | to_hub.Tool() | to_hub.Asked() | to_hub.Place() | to_hub.Reply() | to_hub.Failed()
			| to_hub.Died()
		):
			pass
		case _:
			assert_never(event)

	number = hub.store.add_event(conversation.id, kind, fields) if kind in KEPT else 0
	await hub.broadcast({"kind": "event", "conversation": conversation.id, "id": number, "type": kind, "at": time.time()} | fields)
	match event:
		case to_hub.Reply(text=text) if number and conversation.id in hub.listening.values():
			voice.voice_of(hub, number, text)
		case _:
			pass
	await queues.follow_turn(hub, conversation.id, kind, runner)


async def on_prompt(hub: Hub, runner: str, conversation: Conversation, event: to_hub.Prompt) -> None:
	""" A prompt the runner was given by another way, such as the PC's microphone, makes it the one that holds the conversation,
	which takes its title from it unless the app wrote it, such as a child session's report. """
	conversation.runner, conversation.updated = runner, time.time()
	if not event.origin:
		conversation.title = conversation.title or title_of(event.text)
	hub.store.save(conversation)
	await hub.broadcast({"kind": "conversation", **conversation.public()})


async def adopt(hub: Hub, runner: str, message: to_hub.Adopt) -> None:
	""" A conversation a runner started by itself, such as one the PC app's voice talks to: the hub lists it as held there. """
	existing = hub.store.conversation(message.conversation)
	title = message.title.strip()
	if existing and (not title or existing.title == title):
		return
	conversation = existing or Conversation(message.conversation, runner=runner, updated=time.time())
	conversation.title = title or conversation.title
	hub.store.save(conversation)
	await hub.broadcast({"kind": "conversation", **conversation.public()})


async def on_pc_message(hub: Hub, message: to_hub.Located | to_hub.Matrix | to_hub.Appearance | to_hub.Agents) -> None:
	""" Handles what only the PC tells: the paths of dropped items, its tool matrix, her appearance and its agents' usage. """
	match message:
		case to_hub.Located(request=request, paths=paths):
			await hub.broadcast({"kind": "located", "request": request, "paths": paths})
		case to_hub.Matrix():
			await appearance.on_matrix(hub, message)
		case to_hub.Appearance():
			await appearance.on_appearance(hub, message)
		case to_hub.Agents(agents=agents):
			hub.store.set_agents(agents)
		case _:
			assert_never(message)


async def left(hub: Hub, name: str, socket: WebSocket) -> None:
	""" Forgets a runner that went away, with the turns it ran, and tells the clients. """
	if hub.runners.get(name) is socket:
		del hub.runners[name]
		await queues.forget_turns(hub, name)
		if name == "pc":
			hub.voice = ""
			await hub.broadcast({"kind": "voice", "conversation": ""})
	await hub.broadcast({"kind": "runners", "runners": sorted(hub.runners)})


def fields_of(event: to_hub.Events) -> tuple[str, JsonDict]:
	""" The `type` of an event of a runner, and the fields it carries besides its `kind` and `conversation`,
	as the hub keeps them and passes them on. """
	fields: JsonDict = msgspec.to_builtins(event)
	return fields.pop("type"), {name: value for name, value in fields.items() if name not in ("kind", "conversation")}


def keep_pictures(hub: Hub, pictures: list[to_runner.Picture]) -> list[str]:
	""" Keeps the pictures of a tool's result apart, as the names the history holds in their place. """
	names: list[str] = []
	for image in placement.fit(pictures):
		try:
			names.append(hub.store.keep_image(image.type, image.data))
		except ValueError:
			LOG.warning("A tool's picture could not be read")
	return names


def added_since(before: JsonDict | None, used: int) -> int:
	""" The tokens the context gained since the measure before the last change, which a measure of the same size keeps.

	>>> added_since(None, 900), added_since({"used": 900, "added": 0}, 1500)
	(0, 600)
	>>> added_since({"used": 1500, "added": 600}, 1500)
	600
	"""
	if before is None:
		return 0
	return used - int(before["used"]) if used != before["used"] else int(before.get("added") or 0)


def add_runners(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where a runner connects, with the token of a device of its role. """
	@app.websocket("/ws/runner")
	async def runner(socket: WebSocket) -> None:
		if device := authorize(socket, "runner"):
			await serve(hub, socket, device.name)
		else:
			await socket.close(security.UNAUTHORIZED)

