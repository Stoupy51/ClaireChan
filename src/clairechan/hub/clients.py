""" What a client tells the hub, the history and pictures it reads and the usage it shows. """
# Imports
import asyncio
import logging
import time
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING, assert_never

import msgspec
from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from starlette.requests import HTTPConnection

from clairechan.claude_code import Choice
from clairechan.hub import (
	accounts,
	appearance,
	children,
	from_client,
	live_view,
	placement,
	queues,
	resume,
	runners,
	security,
	to_client,
	voice,
)
from clairechan.hub.store import FILE_BYTES, Conversation, Device, Store
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
SOCKET_ERRORS: tuple[type[Exception], ...] = (WebSocketDisconnect, RuntimeError, OSError)
""" What sending on a socket whose device went away raises. """
RENEW_S: float = 86400.0
""" How old a client's token is when the hub asks the PWA to renew it, so that a phone used now and then keeps it. """
MESSAGE_BYTES: int = 64_000_000
""" The largest WebSocket message the hub reads. It alone bounds the pictures of a prompt, of which about a hundred fit
as the page shrinks them, and it holds a reply with its `IMAGES` of `IMAGE_CHARS` each. """
USAGE_DAYS: int = 30
""" How many days of usage the PWA shows unless it asks for another span. """


# Functions
async def serve(hub: Hub, socket: WebSocket, device: Device | None = None) -> None:
	""" Talks with a client until it goes away, telling it in its `hello` to renew a token that is a day old. """
	await socket.accept()
	hub.clients.add(socket)
	try:
		renew = bool(device and hub.store.lifetime and time.time() - device.issued > RENEW_S)
		await socket.send_text(to_client.encode(msgspec.structs.replace(hub.hello(), renew=renew)))
		if hub.limits_due():
			await hub.send_runner("pc", to_runner.Limits())
		while True:
			try:
				message = from_client.DECODER.decode(await socket.receive_text())
			except msgspec.DecodeError as error:
				LOG.warning("Dropped a message of a client: %s", error)
				continue
			try:
				await on_message(hub, socket, message)
			except Exception as error:
				LOG.exception("Could not do what a client asked: %s", type(message).__name__)
				await socket.send_text(to_client.encode(to_client.Error(text=f"The hub failed: {error}")))
	except SOCKET_ERRORS:
		pass
	finally:
		hub.clients.discard(socket)
		hub.sign_ins.pop(socket, None)
		hub.listening.pop(socket, None)


async def on_message(hub: Hub, socket: WebSocket, message: from_client.Message) -> None:
	match message:
		case from_client.Prompt(conversation=conversation_id, text=text, images=images, runner=runner, model=model, effort=effort):
			if conversation_id not in hub.busy and conversation_id not in hub.waits:
				choice = Choice.offered(model, effort, message.reviewer, message.autocompact)
				await placement.prompt(hub, conversation_id, text, images, runner, choice)
			elif text == to_runner.CLEAR:
				await hub.broadcast(to_client.Error(conversation=conversation_id, text="It runs a turn: clear it once done."))
			else:
				await queues.enqueue(hub, conversation_id, text, images)
		case from_client.Speak(conversation=conversation_id):
			voice.listen(hub, socket, conversation_id)
		case from_client.Unqueue(conversation=conversation_id, id=number):
			await queues.unqueue(hub, conversation_id, number)
		case from_client.Verdict():
			await verdict(hub, message)
		case from_client.Voice(conversation=conversation_id):
			if "pc" in hub.runners and (not conversation_id or speakable(hub, conversation_id)):
				await hub.send_runner("pc", to_runner.Focus(conversation=conversation_id))
		case from_client.Limits():
			await hub.send_runner("pc", to_runner.Limits())
		case from_client.Locate():
			await locate(hub, message)
		case from_client.Reveal(path=path):
			if not await hub.send_runner("pc", to_runner.Reveal(path=path)):
				await hub.broadcast(to_hub.Located(request=path, paths=[]))
		case from_client.MatrixSet():
			await appearance.set_switch(hub, message)
		case from_client.SignIn(runner=runner, engine=engine, name=name, code=code):
			await sign_in(hub, socket, runner, engine, name, code)
		case from_client.Prefer(account=account):
			await accounts.prefer(hub, account)
		case from_client.NameMachine(machine=machine, name=name):
			await hub.name_machine(machine, name)
		case (
			from_client.Stop() | from_client.SendNow() | from_client.Delete() | from_client.Rename() | from_client.Move()
			| from_client.Context() | from_client.Unclear() | from_client.Model() | from_client.Resume() | from_client.Background()
			| from_client.Promote() | from_client.Work() | from_client.Dismiss()
		):
			if conversation := hub.store.conversation(message.conversation):
				await on_conversation(hub, conversation, message)
		case _:
			assert_never(message)


async def on_conversation(hub: Hub, conversation: Conversation, message: from_client.Known) -> None:
	""" Does what the user asked of a conversation the hub has. """
	match message:
		case from_client.Stop():
			hub.queues.pop(conversation.id, None)
			hub.held.pop(conversation.id, None)
			await queues.tell_queue(hub, conversation.id)
			await hub.tell_runner(conversation, to_runner.Stop(conversation=conversation.id))
			# A terminal session, which no runner holds even on a machine that has one, is stopped by its next hook
			hub.stopping.add(conversation.id)
		case from_client.SendNow():
			await queues.send_now(hub, conversation)
		case from_client.Background():
			await hub.tell_runner(conversation, to_runner.Background(conversation=conversation.id))
			# Claude Code reads a prompt typed now with the result of the command, at the step this opens
			if conversation.id not in hub.after_turn:
				await queues.release(hub, conversation.id)
		case from_client.Promote():
			hub.once_released.pop(conversation.id, None)
			await children.promote(hub, conversation)
		case from_client.Model() | from_client.Move() if await children.leaves(hub, conversation, message):
			pass  # Asked again once the sister session is a conversation
		case from_client.Model():
			await placement.choose_model(hub, conversation, message)
		case from_client.Rename(title=title):
			conversation.title = title.strip()
			hub.store.save(conversation)
			await hub.tell_runner(conversation, to_runner.Rename(conversation=conversation.id, title=conversation.title))
			await hub.broadcast(to_client.changed(conversation))
		case from_client.Delete():
			await hub.tell_runner(conversation, to_runner.Forget(conversation=conversation.id))
			drop(hub, conversation.id)
			hub.store.delete(conversation.id)
			await hub.copying.delete(conversation.id)
			await hub.broadcast(to_runner.Deleted(conversation=conversation.id))
		case from_client.Move(runner=runner):
			await placement.move(hub, conversation, runner)
		case from_client.Context():
			if known := hub.contexts.get(conversation.id):
				await hub.broadcast(known)
			await hub.tell_runner(conversation, to_runner.Context(conversation=conversation.id))
		case from_client.Unclear():
			await placement.unclear(hub, conversation)
		case from_client.Resume(at=at):
			await resume.ask(hub, conversation, at)
		case from_client.Work(map=map_id, idea=idea):
			await live_view.link(hub, conversation.id, map_id, idea)
		case from_client.Dismiss():
			hub.store.dismiss(conversation.id)
			await hub.broadcast(to_client.Dismissed(conversation=conversation.id))
		case _:
			assert_never(message)


async def locate(hub: Hub, message: from_client.Locate) -> None:
	""" Asks the PC where files dropped into a client's page lie, which the browser does not tell: none while it is away. """
	looked = to_runner.Locate(request=message.request, items=message.items)
	if "pc" not in hub.runners or not await hub.send_runner("pc", looked):
		await hub.broadcast(to_hub.Located(request=message.request, paths=[]))


def drop(hub: Hub, conversation_id: str) -> None:
	""" Forgets the turn, queues and held prompts of a deleted conversation, so that no waiting queue brings it back. """
	hub.busy.pop(conversation_id, None)
	hub.after_turn.discard(conversation_id)
	hub.queues.pop(conversation_id, None)
	hub.held.pop(conversation_id, None)
	hub.sent_pictures.pop(conversation_id, None)
	hub.stopping.discard(conversation_id)
	hub.contexts.pop(conversation_id, None)
	hub.live.pop(conversation_id, None)
	hub.late.discard(conversation_id)
	if wait := hub.waits.pop(conversation_id, None):
		wait.cancel()


def speakable(hub: Hub, conversation_id: str) -> bool:
	""" Whether the PC's voice may talk to a conversation: one the hub has, a child session taking typed messages only. """
	conversation = hub.store.conversation(conversation_id)
	if not conversation or conversation.child:
		return False
	return conversation.runner == "pc" or conversation_id not in hub.busy


async def verdict(hub: Hub, message: from_client.Verdict) -> None:
	conversation = hub.store.conversation(message.conversation)
	if conversation:
		answer = to_runner.Verdict(
			conversation=message.conversation, request=message.request, allowed=message.allowed, answers=message.answers,
		)
		if not await hub.send_runner(conversation.runner, answer):
			await hub.broadcast(to_client.Error(conversation=conversation.id, text="No runner is connected."))


def add_clients(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where a client connects, and what it reads of the conversations: the history of each and its pictures. """
	@app.get("/api/images/{name}")
	async def image(name: str, connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		path = hub.store.image(name)
		return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000"}) if path else Response(status_code=404)

	@app.get("/api/search")
	async def search(connection: HTTPConnection, q: str) -> JSONResponse:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return JSONResponse(hub.store.search(q), headers={"Cache-Control": "no-store"})

	@app.get("/api/conversations/{conversation_id}/events")
	async def events(
		conversation_id: str, connection: HTTPConnection, after: int = 0, before: int = 2**63 - 1,
		through: int = 0, *, recent: bool = False,
	) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		start = hub.store.page_start(conversation_id, before, through) if recent else 0
		history = hub.store.events(conversation_id, max(after, start), before=before)
		return Response(msgspec.json.encode(history), media_type="application/json", headers={"X-Earlier": str(int(bool(start)))})

	@app.get("/api/conversations/{conversation_id}/messages")
	async def session_messages(conversation_id: str, connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		found = msgspec.json.encode(hub.store.session_messages(conversation_id))
		return Response(found, media_type="application/json", headers={"Cache-Control": "no-store"})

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
	async def usage(connection: HTTPConnection, days: int = USAGE_DAYS) -> JSONResponse:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		days = min(max(days, 1), 366)
		return JSONResponse(store.usage(time.time() - days * 86400) | {"days_shown": days, "heavy_context": runners.HEAVY_CONTEXT})


async def sign_in(hub: Hub, socket: WebSocket, runner: str, engine: str, name: str, code: str) -> None:
	if code:
		target, request = hub.sign_ins.get(socket, ("", ""))
		if target != runner or not request:
			return
	else:
		request = uuid.uuid4().hex
		hub.sign_ins[socket] = runner, request
	sign_in = to_runner.SignIn(request=request, engine=engine, name=name, code=code)
	if not await hub.send_runner(runner, sign_in):
		hub.sign_ins.pop(socket, None)
		await socket.send_text(to_client.encode(to_hub.SignInStatus(request=request, status="failed")))

