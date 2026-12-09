""" What a runner tells the hub, which keeps it in the conversation's history and passes it on to the clients. """
# Imports
import asyncio
import json
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, cast

import msgspec
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from starlette.requests import HTTPConnection
from stouputils.typing import JsonDict

from clairechan.conversations.registry import title_of
from clairechan.hub import appearance, children, placement, queues, security, voice
from clairechan.hub.store import Conversation, Device
from clairechan.hub_protocol import to_runner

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
			message = runner_message(await socket.receive_text())
			try:
				await on_message(hub, name, message)
			except (KeyError, TypeError, ValueError, AttributeError, msgspec.ValidationError) as error:
				LOG.warning("Malformed message from the %s runner, skipped: %r", name, error)
	except WebSocketDisconnect:
		pass
	finally:
		# A handler cancelled as its connection drops still forgets the runner, and tells the clients
		leaving = asyncio.ensure_future(left(hub, name, socket))
		hub.leaving.add(leaving)
		leaving.add_done_callback(hub.leaving.discard)
		await asyncio.shield(leaving)


async def on_message(hub: Hub, name: str, message: JsonDict | None) -> None:
	if message is None:
		raise ValueError("not a message")
	if message.get("kind") == "event":
		await on_event(hub, name, message)
	elif message.get("kind") == "adopt":
		await adopt(hub, name, message)
	elif message.get("kind") in ("copy", "uncopy", "mirror"):
		await on_copy_message(hub, name, message)
	elif message.get("kind") == "child":
		await children.on_child(hub, name, message)
	elif message.get("kind") in ("located", "matrix", "appearance", "agents") and name == "pc":
		await on_pc_message(hub, message)
	elif message.get("kind") == "focus":
		hub.voice = str(message.get("conversation") or "")
		await hub.broadcast({"kind": "voice", "conversation": hub.voice})


async def on_event(hub: Hub, runner: str, message: JsonDict) -> None:
	""" Keeps what a runner tells of a conversation it holds, or of the turn it runs, and passes it on to the clients. """
	conversation = hub.store.conversation(message["conversation"])
	kind = message["type"]
	if conversation is None or (conversation.runner != runner and kind != "prompt" and hub.busy.get(conversation.id) != runner):
		return

	if kind == "prompt":
		await on_prompt(hub, runner, conversation, message)

	fields = {key: value for key, value in message.items() if key not in ("kind", "conversation", "type")}
	if kind == "session":
		conversation.session, conversation.account = fields["session"], fields.get("account", "")
		hub.store.save(conversation)
		return

	if kind == "usage":
		hub.store.add_usage(conversation.id, runner, fields)
		context = int(fields.get("context") or 0)
		heavy = context > HEAVY_CONTEXT
		await hub.broadcast({"kind": "usage", "conversation": conversation.id, "context": context, "heavy": heavy})
		return
	if kind == "context":
		fields["added"] = added_since(hub.contexts.get(conversation.id), fields)
		hub.contexts[conversation.id] = fields
		await hub.broadcast({"kind": "context", "conversation": conversation.id, **fields})
		return
	if kind == "limits":
		hub.limits[fields.get("account", "")] = fields
	if kind == "waiting":
		await queues.hold(hub, conversation.id, str(fields.get("text", "")), fields.get("key"))
		return

	number = keep_event(hub, conversation.id, kind, fields)
	event = {"kind": "event", "conversation": conversation.id, "id": number, "type": kind, "at": time.time()}
	await hub.broadcast(event | fields)

	if kind == "reply" and number and conversation.id in hub.listening.values():
		voice.voice_of(hub, number, str(fields.get("text") or ""))
	await queues.follow_turn(hub, conversation.id, kind, runner)


async def on_prompt(hub: Hub, runner: str, conversation: Conversation, message: JsonDict) -> None:
	""" A prompt the runner was given by another way, such as the PC's microphone, makes it the one that holds the conversation,
	which takes its title from it unless the app wrote it, such as a child session's report. """
	conversation.runner, conversation.updated = runner, time.time()
	if not message.get("origin"):
		conversation.title = conversation.title or title_of(str(message.get("text", "")))
	hub.store.save(conversation)
	await hub.broadcast({"kind": "conversation", **conversation.public()})


async def adopt(hub: Hub, runner: str, message: JsonDict) -> None:
	""" A conversation a runner started by itself, such as one the PC app's voice talks to: the hub lists it as held there. """
	existing = hub.store.conversation(message["conversation"])
	title = str(message.get("title") or "").strip()
	if existing and (not title or existing.title == title):
		return
	cwd = str(message.get("cwd") or "")
	conversation = existing or Conversation(message["conversation"], runner=runner, updated=time.time(), cwd=cwd)
	conversation.title = title or conversation.title
	hub.store.save(conversation)
	await hub.broadcast({"kind": "conversation", **conversation.public()})


async def on_pc_message(hub: Hub, message: JsonDict) -> None:
	""" Handles what only the PC tells: the paths of dropped items, its tool matrix, her appearance and its agents' usage. """
	if message["kind"] == "located":
		await hub.broadcast({"kind": "located", "request": message.get("request"), "paths": message.get("paths") or []})
	elif message["kind"] == "matrix":
		await appearance.on_matrix(hub, message)
	elif message["kind"] == "appearance":
		await appearance.on_appearance(hub, message)
	else:
		hub.store.set_agents(message["agents"])


async def on_copy_message(hub: Hub, name: str, message: JsonDict) -> None:
	""" Hands a runner's message about the copies of its conversations to `copying`. """
	if message["kind"] == "copy":
		await hub.copying.on_copy(name, msgspec.convert(message, to_runner.Copy))
	elif message["kind"] == "uncopy":
		await hub.copying.on_uncopy(name, message)
	else:
		await hub.copying.on_mirror(name, message)


async def left(hub: Hub, name: str, socket: WebSocket) -> None:
	""" Forgets a runner that went away, with the turns it ran, and tells the clients. """
	if hub.runners.get(name) is socket:
		del hub.runners[name]
		await queues.forget_turns(hub, name)
		if name == "pc":
			hub.voice = ""
			await hub.broadcast({"kind": "voice", "conversation": ""})
	await hub.broadcast({"kind": "runners", "runners": sorted(hub.runners)})


def keep_event(hub: Hub, conversation_id: str, kind: str, fields: JsonDict) -> int:
	""" Keeps an event of a runner in the conversation's history when it is of the `KEPT` kinds, and gives its number,
	0 otherwise. The pictures of a tool's result are kept apart, the event holding their names. """
	if kind == "result":
		names: list[str] = []
		for image in placement.readable(fields.get("images") or []):
			try:
				names.append(hub.store.keep_image(image.type, image.data))
			except ValueError:
				LOG.warning("A tool's picture could not be read")
		fields["images"] = names
	return hub.store.add_event(conversation_id, kind, fields) if kind in KEPT else 0


def added_since(before: JsonDict | None, now: JsonDict) -> int:
	""" The tokens the context gained since the measure before the last change, which a measure of the same size keeps.

	>>> added_since(None, {"used": 900}), added_since({"used": 900, "added": 0}, {"used": 1500})
	(0, 600)
	>>> added_since({"used": 1500, "added": 600}, {"used": 1500})
	600
	"""
	if before is None:
		return 0
	return int(now["used"]) - int(before["used"]) if now["used"] != before["used"] else int(before.get("added") or 0)


def runner_message(text: str) -> JsonDict | None:
	""" A runner's message, None unless it is a JSON object whose `conversation`, which an event and an adoption need,
	is a string, and whose `type`, for an event, too.

	>>> runner_message('{"kind": "event", "conversation": "c1", "type": "reply"}')["type"]
	'reply'
	>>> runner_message('{"kind": "event", "type": "reply"}'), runner_message('{"kind": "adopt", "conversation": 4}')
	(None, None)
	>>> runner_message("["), runner_message('{"kind": "event", "conversation": "c1"}'), runner_message('{"kind": "focus"}')
	(None, None, {'kind': 'focus'})
	"""
	try:
		value: object = json.loads(text)
	except ValueError:
		return None
	if not isinstance(value, dict):
		return None

	message = cast(JsonDict, value)
	kind = message.get("kind")
	if kind in ("event", "adopt", "copy", "uncopy") and not isinstance(message.get("conversation"), str):
		return None
	return None if kind == "event" and not isinstance(message.get("type"), str) else message


def add_runners(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where a runner connects, with the token of a device of its role. """
	@app.websocket("/ws/runner")
	async def runner(socket: WebSocket) -> None:
		if device := authorize(socket, "runner"):
			await serve(hub, socket, device.name)
		else:
			await socket.close(security.UNAUTHORIZED)

