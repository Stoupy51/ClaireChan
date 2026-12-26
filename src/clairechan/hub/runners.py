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

from clairechan.conversations.registry import title_of
from clairechan.hub import accounts, appearance, children, live_view, mcp, placement, queues, security, to_client, voice
from clairechan.hub.store import Conversation, Device, Store
from clairechan.hub_protocol import SUBPROTOCOL, sisters, to_hub, to_runner
from clairechan.hub_protocol.pictures import IMAGES, MARKDOWN

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
KEPT: tuple[str, ...] = ("prompt", "said", "thought", "tool", "result", "asked", "answered", "expired", "reply", "failed", "died")
""" The events of a runner the hub keeps in a conversation's history: its prompts are those it was given another way,
its results those of the tool calls that failed or returned pictures. """
HEAVY_CONTEXT: int = 350_000
""" The context, in tokens, above which the PWA suggests going on in a new conversation: each step reads it all again. """


# Functions
async def serve(hub: Hub, socket: WebSocket, name: str) -> None:
	""" Hands prompts to a runner and follows its events until it goes away. """
	await socket.accept(subprotocol=SUBPROTOCOL)
	hub.runners[name] = socket
	try:
		await hub.send_runner(name, hub.listing())
		await hub.copying.connected(name)
		await hub.broadcast(to_client.Runners(runners=sorted(hub.runners)))
		await queues.resume_queues(hub, name)
		while True:
			text = await socket.receive_text()
			try:
				message = to_hub.DECODER.decode(text)
			except msgspec.DecodeError as error:
				LOG.warning("Dropped a message of the %s runner: %s", name, error)
				continue
			# One that fails must not cut the machine, and the turns it runs with it
			try:
				await on_message(hub, name, message)
			except Exception:
				LOG.exception("Could not take the %s runner's %s", name, type(message).__name__)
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
		case to_hub.Event(conversation=conversation, event=event):
			await on_event(hub, name, conversation, event)
		case to_hub.Adopt():
			await adopt(hub, name, message)
		case to_runner.Copy():
			await hub.copying.on_copy(name, message)
		case to_hub.Uncopy():
			await hub.copying.on_uncopy(name, message)
		case to_hub.Mirror():
			await hub.copying.on_mirror(name, message)
		case to_hub.Tasks(request=request) | to_hub.Transcribed(request=request):
			if (waiting := hub.asked.get(request)) and not waiting.done():
				waiting.set_result(message)
		case to_hub.VideoPiece(request=request):
			if pieces := hub.videos.get(request):
				pieces.put_nowait(message)
		case to_hub.Child(state=sisters.MADE_STATE):
			await children.on_made(hub, name, message)
		case to_hub.Child():
			await children.on_child(hub, name, message)
			await children.follow_asks(hub, name, message)
		case to_hub.Located() | to_hub.Matrix() | to_hub.Appearance() | to_hub.Agents():
			if name == "pc":
				await on_pc_message(hub, message)
		case to_hub.SignInStatus():
			await sign_in_status(hub, name, message)
		case to_hub.Accounts():
			await accounts.on_accounts(hub, name, message)
		case to_hub.Focus(conversation=conversation):
			if name == "pc":
				await focus(hub, conversation)
		case to_hub.Mcp() | to_runner.McpAnswer():
			await mcp.on_message(hub, name, message)
		case _:
			assert_never(message)


async def focus(hub: Hub, conversation_id: str) -> None:
	conversation = hub.store.conversation(conversation_id)
	pc = hub.accounts.get("pc")
	if conversation and conversation.runner != "pc" and pc and conversation.account in pc.models:
		if conversation_id in hub.busy or conversation.child:
			return
		await hub.tell_runner(conversation, to_runner.Forget(conversation=conversation_id))
		conversation.runner, conversation.pinned = "pc", False
		hub.store.save(conversation)
		await hub.broadcast(to_client.changed(conversation))

	hub.voice = conversation_id
	await hub.broadcast(to_client.Voice(conversation=conversation_id))


async def on_event(hub: Hub, runner: str, conversation_id: str, event: to_hub.Events | to_hub.Live) -> None:
	""" Keeps what a runner tells of a conversation it holds, or of the turn it runs, and passes it on to the clients. """
	if isinstance(event, to_hub.Limits) and runner == "pc" and not conversation_id:
		hub.limits[event.account] = to_client.Limit.of(event)
		await hub.broadcast(to_client.frame("", *to_client.fields_of(event)))
		return

	conversation = hub.store.conversation(conversation_id)
	if conversation is None:
		return
	match event:
		case to_hub.Prompt():
			await on_prompt(hub, runner, conversation, event)
		case _ if conversation.runner != runner and hub.busy.get(conversation.id) != runner:
			return
		case _:
			pass

	kind, fields = to_client.fields_of(event)
	match event:
		case to_hub.Session():
			accounts.on_session(hub, conversation, event)
			hub.store.save(conversation)
			await hub.broadcast(to_client.changed(conversation))
			return
		case to_hub.Usage(context=context):
			hub.store.add_usage(conversation.id, runner, event)
			if known := hub.contexts.get(conversation.id):
				hub.contexts[conversation.id] = known.grown(context)
			await hub.broadcast(to_client.Usage(conversation=conversation.id, context=context, heavy=context > HEAVY_CONTEXT))
			return
		case to_hub.Context():
			await on_context(hub, conversation.id, event)
			return
		case to_hub.Waiting(text=text, key=key):
			await queues.hold(hub, conversation.id, text, key)
			return
		case to_hub.Live():
			hub.live[conversation.id] = event
			await hub.broadcast(to_client.frame(conversation.id, kind, fields))
			return
		case to_hub.Limits():
			hub.limits[event.account] = to_client.Limit.of(event)
		case to_hub.Result(images=images):
			fields["images"] = keep_pictures(hub.store, images)
		case to_hub.Reply(images=links) if links:
			fields = keep_reply(hub.store, event)
		case (
			to_hub.Prompt() | to_hub.Said() | to_hub.Tool() | to_hub.Asked() | to_hub.Answered() | to_hub.Expired() | to_hub.Place()
			| to_hub.Thought() | to_hub.Reply() | to_hub.Failed() | to_hub.Died()
		):
			pass
		case _:
			assert_never(event)

	number = hub.store.add_event(conversation.id, kind, fields) if kind in KEPT else 0
	await hub.broadcast(to_client.frame(conversation.id, kind, {"id": number, "at": time.time()} | fields))
	match event:
		case to_hub.Reply(text=text) if text:
			if hub.notifications:
				hub.notifications.on_reply(conversation.id, text)
			if number and conversation.id in hub.listening.values():
				voice.voice_of(hub, number, text)
		case to_hub.Asked(tool=tool, detail=detail) if hub.notifications:
			hub.notifications.on_asked(conversation.id, tool, detail)
		case _:
			pass
	await live_view.on_steps(hub, conversation.id, [{"kind": kind} | fields])
	await queues.follow_turn(hub, conversation.id, kind, runner)


async def on_context(hub: Hub, conversation_id: str, event: to_hub.Context) -> None:
	""" Tells the clients what fills a conversation's context, with the tokens it gained since the measure before. """
	known = hub.contexts.get(conversation_id)
	context = to_client.Context(
		conversation=conversation_id, model=event.model, used=event.used, window=event.window, categories=event.categories,
		mcp_tools=event.mcp_tools, mcp_deferred=event.mcp_deferred, agents=event.agents,
		added=known.grown(event.used).added if known else 0, estimated=event.estimated,
	)
	hub.contexts[conversation_id] = context
	await hub.broadcast(context)


async def on_prompt(hub: Hub, runner: str, conversation: Conversation, event: to_hub.Prompt) -> None:
	""" A prompt the runner was given by another way, such as the PC's microphone, makes it the one that holds the conversation,
	which takes its title from it unless the app wrote it, such as a child session's report. """
	conversation.runner, conversation.updated, conversation.resume_at = runner, time.time(), 0
	if not event.origin:
		conversation.title = conversation.title or title_of(event.text)
	hub.store.save(conversation)
	await hub.broadcast(to_client.changed(conversation))


async def adopt(hub: Hub, runner: str, message: to_hub.Adopt) -> None:
	""" A conversation a runner started by itself, such as one the PC app's voice talks to: the hub lists it as held there.
	A sister session it made one of its conversations is one from then on, and compacts at the window it had. """
	existing = hub.store.conversation(message.conversation)
	title = message.title.strip()
	if existing and not existing.child and (not title or existing.title == title):
		return
	conversation = existing or Conversation(message.conversation, runner=runner, updated=time.time())
	conversation.title = title or conversation.title
	if conversation.child:
		known = hub.contexts.get(conversation.id)
		conversation.child, conversation.updated, conversation.autocompact = "", time.time(), known.window if known else 0
	hub.store.save(conversation)
	await hub.broadcast(to_client.changed(conversation))
	await children.once_released(hub, conversation)


async def on_pc_message(hub: Hub, message: to_hub.Located | to_hub.Matrix | to_hub.Appearance | to_hub.Agents) -> None:
	""" Handles what only the PC tells: the paths of dropped items, its tool matrix, her appearance and its agents' usage. """
	match message:
		case to_hub.Located():
			await hub.broadcast(message)
		case to_hub.Matrix():
			mcp.keep_pc_tools(hub, message.remote)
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
		hub.accounts.pop(name, None)
		await hub.broadcast(accounts.listed(hub))
		await queues.forget_turns(hub, name)
		if name == "pc":
			hub.voice = ""
			await hub.broadcast(to_client.Voice(conversation=""))
	await hub.broadcast(to_client.Runners(runners=sorted(hub.runners)))


def keep_reply(store: Store, reply: to_hub.Reply) -> to_client.Fields:
	names = {link: name for link, image in list(reply.images.items())[:IMAGES] for name in keep_pictures(store, [image])}
	text = MARKDOWN.sub(lambda m: f"![{m['alt']}](/api/images/{names[m['path']]})" if m["path"] in names else m[0], reply.text)
	return {"text": text, "images": list(names.values()), "paths": {name: reply.images[link].path for link, name in names.items()}}


def keep_pictures(store: Store, pictures: list[to_runner.Picture]) -> list[str]:
	""" Keeps the pictures apart, returning the names the history holds in their place. """
	names: list[str] = []
	for image in placement.fit(pictures):
		try:
			names.append(store.keep_image(image.type, image.data))
		except (OSError, ValueError):
			LOG.warning("A picture could not be kept")
	return names


def add_runners(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Where a runner connects, with the token of a device of its role. """
	@app.websocket("/ws/runner")
	async def runner(socket: WebSocket) -> None:
		device = authorize(socket, "runner")
		if device is None:
			await socket.close(security.UNAUTHORIZED)
		elif SUBPROTOCOL in socket.scope["subprotocols"]:
			await serve(hub, socket, device.name)
		else:
			# Accepted only to tell it why: a refused handshake never reaches the runner as a close code
			offered = ", ".join(socket.scope["subprotocols"]) or "none"
			await socket.accept()
			await socket.close(security.UPGRADE_REQUIRED, f"The hub speaks {SUBPROTOCOL}, not {offered[:40]}")



async def sign_in_status(hub: Hub, name: str, message: to_hub.SignInStatus) -> None:
	request, status = message.request, message.status
	for client, login in list(hub.sign_ins.items()):
		if login == (name, request):
			if status != "waiting":
				hub.sign_ins.pop(client, None)
			try:
				await client.send_text(to_client.encode(message))
			except (RuntimeError, OSError, WebSocketDisconnect):
				hub.sign_ins.pop(client, None)

