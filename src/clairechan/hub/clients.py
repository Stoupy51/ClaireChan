""" What a client tells the hub, the history and pictures it reads and the usage it shows. """
# Imports
import asyncio
import json
import logging
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any, cast

import msgspec
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from starlette.requests import HTTPConnection
from stouputils.typing import JsonDict

from clairechan.claude_code import Choice
from clairechan.hub import appearance, placement, queues, runners, security, voice
from clairechan.hub.store import FILE_BYTES, Device, Store
from clairechan.hub_protocol import to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
SOCKET_ERRORS: tuple[type[Exception], ...] = (WebSocketDisconnect, RuntimeError, OSError)
""" What sending on a socket whose device went away raises. """
LOCATED: int = 20
""" The most dropped items the PC looks for at once. """
RENEW_S: float = 86400.0
""" How old a client's token is when the hub asks the PWA to renew it, so that a phone used now and then keeps it. """
MESSAGE_BYTES: int = placement.IMAGES * placement.IMAGE_CHARS + 1_000_000
""" The largest WebSocket message the hub reads: a prompt with its most pictures, each of the largest, and its text. """
REQUIRED: dict[str, tuple[str, ...]] = {
	"prompt": (), "speak": (), "unqueue": ("conversation",), "stop": ("conversation",), "delete": ("conversation",),
	"rename": ("conversation", "title"), "verdict": ("conversation", "request", "allowed"), "move": ("conversation",),
	"voice": ("conversation",), "context": ("conversation",), "locate": ("request", "items"), "matrix_set": ("path", "on"),
	"model": ("conversation",),
}
""" The fields each kind of a client's message needs. """
FIELDS: dict[str, type] = {
	"conversation": str, "text": str, "title": str, "request": str, "runner": str, "allowed": bool, "images": list, "items": list,
	"answers": dict, "path": str, "on": bool, "revision": int, "model": str, "effort": str,
}
""" The type of each field of a client's message, when it has it. """
USAGE_DAYS: int = 30
""" How many days of usage the PWA shows unless it asks for another span. """


# Functions
async def serve(hub: Hub, socket: WebSocket, device: Device | None = None) -> None:
	""" Talks with a client until it goes away, telling it in its `hello` to renew a token that is a day old. """
	await socket.accept()
	hub.clients.add(socket)
	try:
		renew = bool(device and hub.store.lifetime and time.time() - device.issued > RENEW_S)
		await socket.send_json(hub.hello() | {"renew": renew})
		while True:
			message = message_of(await socket.receive_text())
			if message is None:
				LOG.warning("Malformed message from a client, skipped")
			elif message["kind"] == "speak":
				voice.listen(hub, socket, str(message.get("conversation") or ""))
			else:
				await on_message(hub, message)
	except SOCKET_ERRORS:
		pass
	finally:
		hub.clients.discard(socket)
		hub.listening.pop(socket, None)


async def on_message(hub: Hub, message: JsonDict) -> None:
	match message.get("kind"):
		case "prompt" if (conversation_id := message.get("conversation") or "") in hub.busy or conversation_id in hub.waits:
			await queues.enqueue(hub, conversation_id, message.get("text") or "", message.get("images") or [])
		case "prompt":
			conversation_id, text = message.get("conversation") or "", message.get("text") or ""
			await placement.prompt(hub, conversation_id, text, message.get("images"), message.get("runner") or "", Choice.of(message))
		case "unqueue":
			await queues.unqueue(hub, message["conversation"], message.get("id"))
		case "stop" if conversation := hub.store.conversation(message["conversation"]):
			hub.queues.pop(conversation.id, None)
			hub.held.pop(conversation.id, None)
			await queues.tell_queue(hub, conversation.id)
			await hub.tell_runner(conversation, to_runner.Stop(conversation=conversation.id))
			# A terminal session, which no runner holds even on a machine that has one, is stopped by its next hook
			hub.stopping.add(conversation.id)
		case "model" if conversation := hub.store.conversation(message["conversation"]):
			await placement.choose_model(hub, conversation, message)
		case "rename" if conversation := hub.store.conversation(message["conversation"]):
			conversation.title = message["title"].strip()
			hub.store.save(conversation)
			await hub.tell_runner(conversation, to_runner.Rename(conversation=conversation.id, title=conversation.title))
			await hub.broadcast({"kind": "conversation", **conversation.public()})
		case "delete" if conversation := hub.store.conversation(message["conversation"]):
			await hub.tell_runner(conversation, to_runner.Forget(conversation=conversation.id))
			drop(hub, conversation.id)
			hub.store.delete(conversation.id)
			await hub.copying.delete(conversation.id)
			await hub.broadcast({"kind": "deleted", "conversation": conversation.id})
		case "verdict":
			await verdict(hub, message["conversation"], message["request"], bool(message["allowed"]), message.get("answers"))
		case "move" if (conversation := hub.store.conversation(message["conversation"])) and message.get("runner"):
			await placement.move(hub, conversation, str(message["runner"]))
		case "context" if conversation := hub.store.conversation(message["conversation"]):
			if known := hub.contexts.get(conversation.id):
				await hub.broadcast({"kind": "context", "conversation": conversation.id, **known})
			await hub.tell_runner(conversation, to_runner.Context(conversation=conversation.id))
		case "locate":
			await locate(hub, message)
		case "matrix_set":
			await appearance.set_switch(hub, message)
		case "voice" if "pc" in hub.runners and (not message["conversation"] or speakable(hub, message["conversation"])):
			await hub.send_runner("pc", to_runner.Focus(conversation=message["conversation"]))
		case _:
			LOG.warning("Unknown message from a client: %s", message.get("kind"))


async def locate(hub: Hub, message: JsonDict) -> None:
	""" Asks the PC where files dropped into a client's page lie, which the browser does not tell: none while it is away. """
	try:
		items = msgspec.convert(message.get("items") or [], list[to_runner.Dropped])[:LOCATED]
	except msgspec.ValidationError:
		items = []
	request = message["request"]
	if "pc" not in hub.runners or not await hub.send_runner("pc", to_runner.Locate(request=request, items=items)):
		await hub.broadcast({"kind": "located", "request": request, "paths": []})


def drop(hub: Hub, conversation_id: str) -> None:
	""" Forgets the turn, queues and held prompts of a deleted conversation, so that no waiting queue brings it back. """
	hub.busy.pop(conversation_id, None)
	hub.queues.pop(conversation_id, None)
	hub.held.pop(conversation_id, None)
	hub.sent_pictures.pop(conversation_id, None)
	hub.stopping.discard(conversation_id)
	hub.contexts.pop(conversation_id, None)
	hub.late.discard(conversation_id)
	if wait := hub.waits.pop(conversation_id, None):
		wait.cancel()


def speakable(hub: Hub, conversation_id: str) -> bool:
	""" Whether the PC's voice may talk to a conversation: one the hub has, a child session taking typed messages only. """
	conversation = hub.store.conversation(conversation_id)
	return conversation is not None and not conversation.child


async def verdict(hub: Hub, conversation_id: str, request: str, allowed: bool, answers: dict[str, str] | None) -> None:
	conversation = hub.store.conversation(conversation_id)
	if conversation:
		message = to_runner.Verdict(conversation=conversation_id, request=request, allowed=allowed, answers=answers)
		await hub.send_runner(conversation.runner, message)


def message_of(text: str) -> JsonDict | None:
	""" A client's message, None unless it is a known kind with the fields it needs, each of its type.

	>>> message_of('{"kind": "rename", "conversation": "c1", "title": "Le site"}')["title"]
	'Le site'
	>>> message_of('{"kind": "rename", "conversation": "c1"}'), message_of('{"kind": "stop", "conversation": 4}'), message_of("[")
	(None, None, None)
	"""
	try:
		message: object = json.loads(text)
	except ValueError:
		return None

	if not isinstance(message, dict) or (kind := cast(JsonDict, message).get("kind")) not in REQUIRED:
		return None
	fields = cast(JsonDict, message)
	if any(name not in fields for name in REQUIRED[kind]):
		return None
	if any(name in fields and fields[name] is not None and not isinstance(fields[name], kind_of) for name, kind_of in FIELDS.items()):
		return None

	images: list[object] = fields.get("images") or []
	return fields if all(isinstance(image, dict) for image in images) else None


def add_clients(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where a client connects, and what it reads of the conversations: the history of each and its pictures. """
	@app.get("/api/images/{name}")
	async def image(name: str, connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		path = hub.store.image(name)
		return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000"}) if path else Response(status_code=404)

	@app.get("/api/conversations/{conversation_id}/events")
	async def events(conversation_id: str, connection: HTTPConnection, after: int = 0) -> Any:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return hub.store.events(conversation_id, after)

	@app.websocket("/ws/client")
	async def client(socket: WebSocket) -> None:
		if device := authorize(socket, "client"):
			await serve(hub, socket, device)
		else:
			# Closed before the handshake, a browser would only see a failed connection and never learn that its token is refused
			await socket.accept()
			await socket.close(security.UNAUTHORIZED)


def add_files(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], store: Store) -> None:
	""" Keeps a file dropped for a conversation of the server, and answers its path there, which the client puts in its prompt.
	The hub never serves these files back. """

	@app.post("/api/files")
	async def upload(request: Request, name: str = "") -> JSONResponse:
		if not authorize(request, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		data = await security.body_of(request, FILE_BYTES)
		if data is None:
			return JSONResponse({"error": f"larger than {FILE_BYTES // 1_000_000} MB"}, status_code=413)
		try:
			path = await asyncio.to_thread(store.keep_file, name, data)
		except ValueError as error:
			return JSONResponse({"error": str(error)}, status_code=415)
		return JSONResponse({"path": str(path)})


def add_usage(app: FastAPI, store: Store, authorize: Callable[[HTTPConnection, str], Device | None]) -> None:
	""" Serves what the turns used over the last days, which the PWA's consumption page shows. """
	@app.get("/api/usage")
	async def usage(connection: HTTPConnection, days: int = USAGE_DAYS) -> Any:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		days = min(max(days, 1), 366)
		return store.usage(time.time() - days * 86400) | {"days_shown": days, "heavy_context": runners.HEAVY_CONTEXT}

