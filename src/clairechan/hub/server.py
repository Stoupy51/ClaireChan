""" The hub's web server: the clients (her PWA, her PC) and the runners connect over WebSockets, from the VPN or the home network.

A client sends `prompt` (`conversation`, empty for a new one, and `text`), `new` (`title`), `rename`, `delete`, `verdict`,
`move` (`conversation`, `runner`), which hands a conversation to another machine, `voice`, which has the PC's voice talk to one,
`context` (`conversation`), which asks what fills its context,
and `speak` (`conversation`, empty for none), the conversation whose replies it says aloud: the hub readies their Japanese sound,
served at `VOICE_URL`.
It is told `hello` (`conversations`, `runners`, `voice`, `speech`: whether the hub has a voice),
`conversation`, `deleted`, `event` (`conversation`, `id`, `type`), `runners`,
`voice` (the conversation the PC's voice talks to), `error`,
and `context` (`conversation`, the fields of `stream.breakdown` and `added`, the tokens gained since the measure before).
A runner, named after its device (`pc`, `server`), is sent `prompt` (`conversation`, `session`, `account`, `text`, `history`),
`verdict`, `rename`, `forget`, `context`, and `focus` and `child_prompt` (the PC only).
It sends `event` (`conversation`, `type`: `session`, `said`, `tool`, `asked`, `limits`, `context`, `reply`, `failed` or `died`),
`adopt`, `focus` and `child` (`conversation`, `title`, `state`, `session`, `cwd`, `start`, `events`):
a child session it started in the background, which clients see among the conversations with the steps it gained, and write to.
"""
# Imports
import asyncio
import base64
import binascii
import contextlib
import ipaddress
import json
import logging
import re
import struct
import time
import tomllib
from collections.abc import Awaitable, Callable, Iterable
from pathlib import Path
from typing import Any, Protocol, cast
from urllib.parse import urlsplit

from fastapi import FastAPI, Request, Response, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import HTTPConnection
from stouputils.typing import JsonDict

from clairechan.agents.conversations import title_of
from clairechan.agents.events import PICTURES, STOPPED, outcome_of, shortened
from clairechan.agents.handoff import moved_notice
from clairechan.claude_code import Choice, hooks
from clairechan.config import APP_DATA
from clairechan.hub.copying import Copying, Notifier as CopyNotifier
from clairechan.hub.ears import Ears
from clairechan.hub.push import DEFAULT_TITLE, notification
from clairechan.hub.store import CHILD_STATES, FILE_BYTES, IMAGE_TYPES, Conversation, Device, Store

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
PREFERENCE: tuple[str, ...] = ("pc", "server")
""" The runners a new conversation goes to, the first connected one: the PC when it is on, otherwise the server.
A conversation stays on its runner afterwards, connected or not, until the user moves it. """
UNAUTHORIZED: int = 4401
""" The WebSocket close code of an unknown token, a device of the wrong role, or an address outside the networks of `hub.toml`. """
KEPT: tuple[str, ...] = ("prompt", "said", "tool", "result", "asked", "reply", "failed", "died")
""" The events of a runner the hub keeps in a conversation's history: its prompts are those it was given another way,
its results those of the tool calls that failed or returned pictures. """
STATIC: Path = Path(__file__).with_name("static")
""" The PWA: a page, its script and style, its manifest, its service worker and icons, without a build step. """
IMAGES: int = 4
""" The most pictures a prompt or a tool's result carries. """
MACHINES: Path = APP_DATA / "machines.toml"
""" The name the PWA shows for each machine, by its id (`pc`, `server`, `wsl`): `server = "Home server"`, one per line. """
IMAGE_CHARS: int = 8_000_000
""" The largest picture a prompt carries, in base64: about 6 MB, far above the ones the PWA shrinks before sending. """
MESSAGE_BYTES: int = IMAGES * IMAGE_CHARS + 1_000_000
""" The largest WebSocket message the hub reads: a prompt with its most pictures, each of the largest, and its text. """
RECORDING_BYTES: int = 10_000_000
""" The largest recording transcribed, about ten minutes of Opus. """
LOCATED: int = 20
""" The most dropped items the PC looks for at once. """
HOOK_BYTES: int = 16_000_000
""" The largest hook of a terminal session read, which holds a whole tool input, such as a file written. """
IMPORT_BYTES: int = 256_000_000
""" The largest set of past sessions imported at once. """
PUSH_BYTES: int = 64_000
""" The largest push subscription read, a few hundred bytes in fact. """
GRACE: float = 45.0
""" How long the queue of a runner that is away waits for it quietly before the clients are told it is late.
Its prompts still wait there until it comes back, the conversation is moved by hand, or they are cancelled.
A restart of the PC's app takes 10 to 20 s, and its link tries again within 10 s.
45 s covers both with room for a slow start, and the user still hears of it within the minute. """
SECURITY_HEADERS: dict[str, str] = {
	"Content-Security-Policy": (
		"default-src 'self'; img-src 'self' data: blob:; media-src 'self' blob:; connect-src 'self'; "
		"frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
	),
	"X-Content-Type-Options": "nosniff",
	"Referrer-Policy": "no-referrer",
	"Permissions-Policy": "microphone=(self), camera=(), geolocation=()",
	"Strict-Transport-Security": "max-age=31536000",
}

type Transcriber = Callable[[bytes], tuple[str, str]]
""" The text and the language of a recording. """
type Speaker = Callable[[str], bytes | None]
""" The WAV sound of a reply said in her voice, None when it cannot be said. """
VOICE_URL: str = "/api/conversations/{conversation_id}/events/{number}/voice"
""" Where a client fetches the WAV sound of a reply, said in Japanese in her voice. """
USAGE_DAYS: int = 30
""" How many days of usage the PWA shows unless it asks for another span. """
LIVE_STEPS: int = 20
""" The most steps of a child session sent to the clients one by one: past that, they read its history again. """
HEAVY_CONTEXT: int = 350_000
""" The context, in tokens, above which the PWA suggests going on in a new conversation: each step reads it all again. """
VOICES_KEPT: int = 32
""" The sounds of the last replies kept, for a phone that asks again or a second phone. """
SOCKET_ERRORS: tuple[type[Exception], ...] = (WebSocketDisconnect, RuntimeError, OSError)
""" What sending on a socket whose device went away raises. """
MAX_NAME: int = 40
""" Letters of her name the hub keeps. """
MAX_FACE: int = 400_000
""" Length of the data URLs of her face and her icon the hub keeps, a 192-pixel PNG weighing a tenth of it. """
FACE_URL: str = "data:image/png;base64,"
ICON_URL: str = "data:image/x-icon;base64,"
REQUIRED: dict[str, tuple[str, ...]] = {
	"prompt": (), "new": (), "speak": (), "unqueue": ("conversation",), "stop": ("conversation",), "delete": ("conversation",),
	"rename": ("conversation", "title"), "verdict": ("conversation", "request", "allowed"), "move": ("conversation",),
	"voice": ("conversation",), "context": ("conversation",), "locate": ("request", "items"), "matrix_set": ("path", "on"),
	"model": ("conversation",),
}
""" The fields each kind of a client's message needs. """
PUSH_SERVICES: tuple[str, ...] = (
	"fcm.googleapis.com", "push.services.mozilla.com", "push.apple.com", "notify.windows.com",
)
""" The push services of the browsers, the only hosts a subscription's endpoint may name, with their subdomains:
the hub posts to it, which must never reach a machine of its own networks. """
RENEW_S: float = 86400.0
""" How old a client's token is when the hub asks the PWA to renew it, so that a phone used now and then keeps it. """
TERMINAL: str = "-terminal"
""" The end of the name of a terminal's device, such as `pc-terminal`, the rest being its machine. """
FIELDS: dict[str, type] = {
	"conversation": str, "text": str, "title": str, "request": str, "runner": str, "allowed": bool, "images": list, "items": list,
	"answers": dict, "path": str, "on": bool, "revision": int, "model": str, "effort": str,
}
""" The type of each field of a client's message, when it has it. """
UNPICKED: Choice = Choice()
""" The model and effort of a prompt that names neither. """


# Classes
class Notifier(Protocol):
	""" Sends Web Push notifications, as `hub.push.Pusher` does. """
	@property
	def public_key(self) -> str: ...
	def send(self, subscription: JsonDict, payload: JsonDict) -> bool: ...


class Notifications:
	""" Notifies the subscribed devices of each reply and permission request, on threads, so that nothing waits for a push service. """
	def __init__(self, store: Store, notifier: Notifier) -> None:
		self.store, self.notifier = store, notifier
		self.sending: set[asyncio.Task[None]] = set()
		self.name = ""
		""" Her name as the PC last told it, the title of a conversation that has none, empty for Claire's. """

	def on_event(self, message: JsonDict) -> None:
		conversation = self.store.conversation(message["conversation"])
		if conversation is None or message.get("type") not in ("reply", "asked"):
			return
		asking = message["type"] == "asked"
		text = "" if asking else str(message.get("text") or "")
		tool = notified_tool(message) if asking else ""
		task = asyncio.create_task(self.send(notification(conversation.title or self.name, text, conversation.id, tool)))
		self.sending.add(task)
		task.add_done_callback(self.sending.discard)

	async def send(self, payload: JsonDict) -> None:
		for subscription in self.store.subscriptions():
			if not push_service(str(subscription.get("endpoint", ""))):
				continue
			if not await asyncio.to_thread(self.notifier.send, subscription, payload):
				self.store.unsubscribe(str(subscription["endpoint"]))


class Hub:
	""" Who is connected, and what goes where. """
	notifications: Notifications | None = None
	""" Set when the hub can send Web Push notifications. """
	speaker: Speaker | None = None
	""" Set when the hub says replies in her voice. """

	def __init__(self, store: Store, machines: Path = MACHINES) -> None:
		self.store = store
		self.machines = machines
		self.runners: dict[str, WebSocket] = {}
		self.clients: set[WebSocket] = set()
		self.limits: dict[str, JsonDict] = {}
		""" What each account last told of its limits, by its name. """
		self.voice = ""
		""" The conversation the PC's voice talks to, which its push to talk goes to, while the PC is connected. """
		self.busy: dict[str, str] = {}
		""" The runner that runs each conversation's turn, between a prompt and its reply, even once it went elsewhere. """
		self.grace = GRACE
		self.waits: dict[str, asyncio.Task[None]] = {}
		""" The queues waiting for their runner to come back, by conversation. """
		self.leaving: set[asyncio.Future[None]] = set()
		""" The runners being forgotten, kept until done even when their handler is cancelled. """
		self.queues: dict[str, list[JsonDict]] = {}
		""" The prompts sent while their conversation's turn runs, by conversation: shown at the bottom of its thread,
		which the user may still cancel, until the turn's next step takes them, as Claude Code does with what is typed. """
		self.stopping: set[str] = set()
		""" The conversations whose turn the phone stopped, which a terminal session is told by its next hook. """
		self.held: dict[str, list[JsonDict]] = {}
		""" The prompts a runner gave its session during a turn, shown until the session takes them. """
		self.sent_pictures: dict[str, list[tuple[str, list[JsonDict]]]] = {}
		""" The pictures sent to a sister session, with how its prompt will start, until that prompt comes back. """
		self.queued = 0
		""" The number of the last prompt put in a queue. """
		self.late: set[str] = set()
		""" The conversations whose queue waited `grace` for their runner, which is still away. """
		self.listening: dict[WebSocket, str] = {}
		""" The conversation each client says the replies of aloud. """
		self.voices: dict[int, asyncio.Task[bytes | None]] = {}
		""" The sounds of the last replies, by event, ready or being made. """
		self.contexts: dict[str, JsonDict] = {}
		""" What last filled each conversation's context, as its runner told it. """
		self.matrix = read_matrix(self.matrix_file)
		""" The PC's tool matrix as it last told it, with when, shown read only while the PC is away. """
		self.appearance = read_matrix(self.appearance_file) or {}
		""" Her name and face as the PC last told them, which the phones show, empty for Claire's. """
		self.renamed: list[Callable[[str], object]] = []
		""" What is told her name as the PC changes it, such as the hub's ears and its translator. """
		self.copying = Copying(self, store.path.parent / "copies")
		self.notices: dict[str, JsonDict] = {}
		""" What the session of each conversation that moved with its copy is told before its next prompt, by conversation. """
		self.ears: object = None
		""" The hub's ears, which take the PC's glossary and tell what Whisper wrote of a request Haiku corrected. """

	@property
	def matrix_file(self) -> Path:
		return self.store.path.with_name("matrix.json")

	async def on_matrix(self, message: JsonDict) -> None:
		""" Keeps the tool matrix the PC sent, and shows it on every client. """
		self.matrix = {key: value for key, value in message.items() if key != "kind"} | {"at": time.time()}
		self.matrix_file.write_text(json.dumps(self.matrix), encoding="utf-8")
		await self.broadcast({"kind": "matrix", "matrix": self.matrix})

	@property
	def appearance_file(self) -> Path:
		return self.store.path.with_name("appearance.json")

	async def on_appearance(self, message: JsonDict) -> None:
		""" Keeps her name, face and icon as the PC sent them, images of reasonable size, and shows name and face to every client. """
		face = str(message.get("face") or "")
		kept = face.startswith(FACE_URL) and len(face) <= MAX_FACE
		name, skin = str(message.get("name") or "")[:MAX_NAME], str(message.get("skin") or "")
		self.appearance = {"name": name, "skin": skin, "face": face if kept else ""}
		self.appearance_file.write_text(json.dumps(self.appearance), encoding="utf-8")
		self.rename()
		if callable(learn := getattr(self.ears, "learn", None)):
			learn(message.get("glossary") or {}, correct=bool(message.get("correct")))

		# Her round icon is for the browser's tab only, so it stays out of what every client receives
		icon = str(message.get("icon") or "")
		sized = icon.startswith(ICON_URL) and len(icon) <= MAX_FACE
		try:
			ico = base64.b64decode(icon.removeprefix(ICON_URL), validate=True) if sized else b""
		except binascii.Error:
			ico = b""

		if ico:
			self.icon_file.write_bytes(ico)
		else:
			self.icon_file.unlink(missing_ok=True)
		if disc := largest_png(ico):
			self.disc_file.write_bytes(disc)
		else:
			self.disc_file.unlink(missing_ok=True)
		await self.broadcast({"kind": "appearance", "appearance": self.appearance})

	@property
	def icon_file(self) -> Path:
		""" Her face in a disc as the PC last sent it, an ICO the PWA's favicon shows. """
		return self.store.path.with_name("icon.ico")

	@property
	def disc_file(self) -> Path:
		""" The largest image of `icon_file`, her face in a disc on a transparent ground, an installed PWA's icon. """
		return self.store.path.with_name("icon.png")

	@property
	def name(self) -> str:
		""" Her name as the PC last told it, Claire's before it ever did. """
		return str(self.appearance.get("name") or "") or DEFAULT_TITLE

	def rename(self) -> None:
		""" Tells her name to the notifications and to what else spells it. """
		if self.notifications:
			self.notifications.name = str(self.appearance.get("name") or "")
		for renamed in self.renamed:
			renamed(self.name)

	def face(self) -> bytes | None:
		""" Her face as the PC last sent it, a PNG, None before it did. """
		face = str(self.appearance.get("face") or "")
		if not face.startswith(FACE_URL):
			return None
		try:
			return base64.b64decode(face.removeprefix(FACE_URL), validate=True)
		except binascii.Error:
			return None

	def manifest(self) -> JsonDict:
		""" The PWA's manifest, with her name and round icon once the PC told them, which an install takes as its name and icon. """
		manifest: JsonDict = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
		name = self.name
		manifest["name"] = manifest["short_name"] = name
		manifest["description"] = str(manifest["description"]).replace(DEFAULT_TITLE, name)
		if self.disc_file.exists():
			# A PNG's width is the first field of its IHDR chunk, right after the signature
			size = int.from_bytes(self.disc_file.read_bytes()[16:20], "big")
			manifest["icons"] = [{"src": "/icon.png", "sizes": f"{size}x{size}", "type": "image/png", "purpose": "any"}]
		return manifest

	async def set_switch(self, message: JsonDict) -> None:
		""" Relays one switch of the matrix to the PC, which owns it and sends the matrix back; refused while the PC is away. """
		switch = {"kind": "matrix_set", "path": message["path"], "on": message["on"], "revision": message.get("revision") or 0}
		if not await self.send_runner("pc", switch):
			await self.broadcast({"kind": "error", "text": "The PC is off: its tools can change only while it is connected."})

	def notifier(self) -> CopyNotifier | None:
		return self.notifications

	async def broadcast(self, message: JsonDict) -> None:
		""" Tells every client, and the runners what becomes of the conversations, which the PC's voice lists and picks too. """
		for client in list(self.clients):
			try:
				await client.send_json(message)
			except SOCKET_ERRORS:
				self.clients.discard(client)
		if message["kind"] == "event" and self.notifications:
			self.notifications.on_event(message)
		if message["kind"] in ("conversation", "deleted"):
			for socket in list(self.runners.values()):
				with contextlib.suppress(*SOCKET_ERRORS):
					await socket.send_json(message)

	async def send_runner(self, name: str, message: JsonDict) -> bool:
		""" Sends a connected runner a message, and says whether it went: the clients are told of a conversation's that did not. """
		socket = self.runners.get(name)
		if socket is None:
			return False
		try:
			await socket.send_json(message)
		except SOCKET_ERRORS as error:
			LOG.warning("Runner %s unreachable: %s", name, error)
			if conversation := message.get("conversation"):
				await self.broadcast({"kind": "error", "conversation": conversation, "text": f"The {name} runner is unreachable."})
			return False
		return True

	def listing(self) -> JsonDict:
		""" The conversations, as a runner is told them when it connects. """
		return {"kind": "conversations", "conversations": [conversation.public() for conversation in self.store.conversations()]}

	def place(self, conversation: Conversation) -> str | None:
		""" The runner the conversation's next prompt goes to: the one that holds it, even away, else the preferred connected one.
		The PC also takes back from the server what the user did not put there. """
		taken_back = conversation.runner == "server" and not conversation.pinned and "pc" in self.runners
		if conversation.runner and not taken_back:
			return conversation.runner
		return next((name for name in (*PREFERENCE, *self.runners) if name in self.runners), None)

	async def prompt(
		self, conversation_id: str, text: str, images: list[JsonDict] | None = None, picked: str = "", choice: Choice = UNPICKED,
	) -> None:
		""" Sends a prompt to the runner of its conversation, with the history that a runner which cannot resume it puts before it.
		A new conversation goes to the `picked` runner when the user picked one, else to the preferred one,
		with the model and effort of `choice`. """
		conversation = self.store.conversation(conversation_id) if conversation_id else None
		if conversation is None:
			conversation = self.store.create(title_of(text))
			conversation.model, conversation.effort = choice.model, choice.effort
			conversation.runner = picked
			# The PWA picks the server by itself while it is the only machine: only a choice between both is the user's
			conversation.pinned = picked == "server" and "pc" in self.runners
			await self.broadcast({"kind": "conversation", **conversation.public()})
		if conversation.child:
			await self.prompt_child(conversation, text, images or [])
			return

		runner = self.place(conversation)
		if runner is None:
			await self.broadcast({"kind": "error", "conversation": conversation.id, "text": "No runner is connected."})
			return
		if runner not in self.runners:
			await self.wait_for_runner(conversation, text, images or [])
			return

		history = self.store.handoff(conversation.id)
		moved = await self.hand_over(conversation, runner)
		notice = self.notices.pop(conversation.id, None)
		conversation.runner = runner
		conversation.title = conversation.title or title_of(text)
		conversation.updated = time.time()
		self.store.save(conversation)

		pictures = readable(images or [])
		try:
			names = [self.store.keep_image(str(image["type"]), str(image["data"])) for image in pictures]
		except ValueError:
			await self.broadcast({"kind": "error", "conversation": conversation.id, "text": "A picture could not be read."})
			return
		fields: JsonDict = ({"text": text, "images": names} if names else {"text": text}) | self.heard(text)
		number = self.store.add_event(conversation.id, "prompt", fields)
		event = {"kind": "event", "conversation": conversation.id, "id": number, "type": "prompt", "at": time.time()}
		await self.broadcast(event | fields)
		await self.broadcast({"kind": "conversation", **conversation.public()})

		# What the runner is sent: the history for a session that does not resume it, or what a copy that moved left behind
		sent = {"conversation": conversation.id, "session": conversation.session, "account": conversation.account}
		sent["cwd"] = conversation.cwd
		sent |= {"title": conversation.title, "text": text, "history": history, "images": pictures, "moved": moved}
		sent |= {"model": conversation.model, "effort": conversation.effort}
		if notice:
			servers = [str(server) for server in notice["servers"]]
			sent["notice"] = moved_notice(str(notice["from"]), runner, str(notice["folder"]), servers)
		if await self.send_runner(runner, {"kind": "prompt", **sent}):
			self.busy[conversation.id] = runner

	async def prompt_child(self, conversation: Conversation, text: str, images: list[JsonDict]) -> None:
		""" Has the runner type the message into a sister session.
		Nothing is kept here: it comes back with the child's steps, once typed, and takes its pictures then. """
		pictures = readable(images)
		typed: JsonDict = {"kind": "child_prompt", "conversation": conversation.id, "text": text, "images": pictures}
		if not await self.send_runner(conversation.runner, typed):
			await self.broadcast({"kind": "error", "conversation": conversation.id, "text": "No runner is connected."})
		elif pictures:
			self.sent_pictures.setdefault(conversation.id, []).append((f"{text} {PICTURES}".lstrip(), pictures))

	def heard(self, prompt: str) -> JsonDict:
		""" What Whisper wrote of a prompt said to the phone that Haiku corrected, as the `heard` field of its event. """
		heard = heard_as(prompt) if callable(heard_as := getattr(self.ears, "heard_as", None)) else ""
		return {"heard": heard} if heard else {}

	async def wait_for_runner(self, conversation: Conversation, text: str, images: list[JsonDict]) -> None:
		""" Queues a prompt for the runner that holds the conversation while it is away, the clients told it is late after `grace`. """
		await self.enqueue(conversation.id, text, images)
		if conversation.id not in self.waits and conversation.id not in self.late:
			self.waits[conversation.id] = asyncio.create_task(self.release_later(conversation.id))

	async def hand_over(self, conversation: Conversation, runner: str) -> bool:
		""" Whether the conversation leaves the runner that held it for `runner`, which then forgets it and starts afresh. """
		if not conversation.runner or conversation.runner == runner:
			return False
		carried = await self.carry(conversation, runner)
		conversation.pinned = False
		return not carried

	def keep_event(self, conversation_id: str, kind: str, fields: JsonDict) -> int:
		""" Keeps an event of a runner in the conversation's history when it is of the `KEPT` kinds, and gives its number,
		0 otherwise. The pictures of a tool's result are kept apart, the event holding their names. """
		if kind == "result":
			names: list[str] = []
			for image in readable(fields.get("images") or []):
				try:
					names.append(self.store.keep_image(str(image["type"]), str(image["data"])))
				except ValueError:
					LOG.warning("A tool's picture could not be read")
			fields["images"] = names
		return self.store.add_event(conversation_id, kind, fields) if kind in KEPT else 0

	async def told_result(self, machine: str, session: str, event: JsonDict) -> bool:
		""" Passes on what a terminal session's tool call gave, as a runner tells it, and says whether the hook told one. """
		result = hooks.result_of(event) if session else None
		if result:
			await self.on_runner_event(machine, {"conversation": session, "type": "result", **outcome_of(result)})
		return result is not None

	async def on_terminal_hook(self, machine: str, event: JsonDict) -> JsonDict:
		""" Follows a session started in a terminal of `machine` by `claire`: listed as held there, its turns shown live.
		Answers an order to stop once the phone stopped its turn, which `claire` turns into what its hook prints to Claude Code.

		Raises:
			PermissionError: The session is a conversation another machine holds.
		"""
		session, hook = str(event.get("session_id", "")), event.get("hook_event_name")
		held = self.store.conversation(session) if session else None
		if held and held.runner not in ("", machine):
			raise PermissionError(session)
		if session in self.stopping and hook in ("PreToolUse", "PostToolUse"):
			self.stopping.discard(session)
			await self.on_runner_event(machine, {"conversation": session, "type": "failed", "text": STOPPED})
			return {"continue": False, "stopReason": "Stopped from the phone."}

		if await self.told_result(machine, session, event):
			return {}
		if not session or hook not in ("UserPromptSubmit", "PreToolUse", "Stop"):
			return {}
		if hook in ("UserPromptSubmit", "Stop"):
			self.stopping.discard(session)

		conversation = self.store.conversation(session)
		if hook == "UserPromptSubmit" or conversation is None:
			title = title_of(str(event.get("prompt", "")))
			conversation = conversation or Conversation(session, title=title, session=session, cwd=str(event.get("cwd", "")))
			conversation.runner, conversation.updated = machine, time.time()
			conversation.pinned = machine == "server"
			self.store.save(conversation)
			await self.broadcast({"kind": "conversation", **conversation.public()})

		await self.on_runner_event(machine, {"conversation": session, **terminal_step(event)})
		if hook == "Stop":
			await self.copying.terminal_turn_ended(session)
		return {}

	async def import_conversations(self, entries: list[JsonDict], *, refresh: bool = False) -> int:
		""" Keeps conversations held before the hub, such as a machine's past Claude Code sessions, and says how many changed:
		the new ones, and with `refresh` those whose transcript went on since, completed with what follows what the hub has. """
		added = await asyncio.to_thread(import_entries, self.store.path, entries, refresh=refresh)
		if added:
			await self.broadcast(self.hello())
			for name in list(self.runners):
				await self.send_runner(name, self.listing())
		return added

	async def verdict(self, conversation_id: str, request: str, allowed: bool, answers: JsonDict | None) -> None:
		conversation = self.store.conversation(conversation_id)
		if conversation:
			message = {"kind": "verdict", "conversation": conversation_id, "request": request, "allowed": allowed, "answers": answers}
			await self.send_runner(conversation.runner, message)

	async def adopt(self, runner: str, message: JsonDict) -> None:
		""" A conversation a runner started by itself, such as one the PC app's voice talks to: the hub lists it as held there. """
		existing = self.store.conversation(message["conversation"])
		title = str(message.get("title") or "").strip()
		if existing and (not title or existing.title == title):
			return
		cwd = str(message.get("cwd") or "")
		conversation = existing or Conversation(message["conversation"], runner=runner, updated=time.time(), cwd=cwd)
		conversation.title = title or conversation.title
		self.store.save(conversation)
		await self.broadcast({"kind": "conversation", **conversation.public()})

	async def on_child(self, runner: str, message: JsonDict) -> None:
		""" Shows a child session a runner started in the background: its name, whether it still works,
		and its steps (`prompt`, `said`, `tool`, `reply`), the `events` that follow its `start` first ones.
		The clients are sent the new steps as they come, or told to read its history again when it was rewritten. """
		state, conversation_id = str(message.get("state") or ""), str(message.get("conversation") or "")
		existing = self.store.conversation(conversation_id)
		if state not in CHILD_STATES or not conversation_id or (existing and not existing.child):
			return
		conversation = existing or Conversation(conversation_id, title=str(message.get("title") or "").strip())
		before = (conversation.child, conversation.session)
		conversation.runner, conversation.child = runner, state
		conversation.session = str(message.get("session") or conversation.session)
		conversation.cwd = str(message.get("cwd") or conversation.cwd)
		self.store.save(conversation)

		events: list[JsonDict] = message.get("events") or []
		sent = self.sent_pictures.get(conversation_id, [])
		added, rewritten = follow_child(self.store, conversation_id, int(message.get("start") or 0), events, sent)
		if existing and not added and before == (conversation.child, conversation.session):
			return
		conversation.updated = time.time()
		self.store.save(conversation)

		for event in [] if rewritten else added:
			fields = {key: value for key, value in event.items() if key != "kind"}
			await self.broadcast({"kind": "event", "conversation": conversation_id, "type": event["kind"], **fields})
		await self.broadcast({"kind": "conversation", **conversation.public(), "rewritten": rewritten})

	async def on_runner_event(self, runner: str, message: JsonDict) -> None:
		""" Keeps what a runner tells of a conversation it holds, or of the turn it runs, and passes it on to the clients. """
		conversation = self.store.conversation(message["conversation"])
		kind = message["type"]
		if conversation is None or (conversation.runner != runner and kind != "prompt" and self.busy.get(conversation.id) != runner):
			return

		if kind == "prompt":
			await self.on_runner_prompt(runner, conversation, message)

		fields = {key: value for key, value in message.items() if key not in ("kind", "conversation", "type")}
		if kind == "session":
			conversation.session, conversation.account = fields["session"], fields.get("account", "")
			self.store.save(conversation)
			return

		if kind == "usage":
			self.store.add_usage(conversation.id, runner, fields)
			context = int(fields.get("context") or 0)
			heavy = context > HEAVY_CONTEXT
			await self.broadcast({"kind": "usage", "conversation": conversation.id, "context": context, "heavy": heavy})
			return
		if kind == "context":
			fields["added"] = added_since(self.contexts.get(conversation.id), fields)
			self.contexts[conversation.id] = fields
			await self.broadcast({"kind": "context", "conversation": conversation.id, **fields})
			return
		if kind == "limits":
			self.limits[fields.get("account", "")] = fields
		if kind == "waiting":
			await self.hold(conversation.id, str(fields.get("text", "")), fields.get("key"))
			return

		number = self.keep_event(conversation.id, kind, fields)
		event = {"kind": "event", "conversation": conversation.id, "id": number, "type": kind, "at": time.time()}
		await self.broadcast(event | fields)

		if kind == "reply" and number and conversation.id in self.listening.values():
			self.voice_of(number, str(fields.get("text") or ""))
		await self.follow_turn(conversation.id, kind, runner)

	async def on_runner_prompt(self, runner: str, conversation: Conversation, message: JsonDict) -> None:
		""" A prompt the runner was given by another way, such as the PC's microphone, makes it the one that holds the conversation,
		which takes its title from it unless the app wrote it, such as a child session's report. """
		conversation.runner, conversation.updated = runner, time.time()
		if not message.get("origin"):
			conversation.title = conversation.title or title_of(str(message.get("text", "")))
		self.store.save(conversation)
		await self.broadcast({"kind": "conversation", **conversation.public()})

	async def follow_turn(self, conversation_id: str, kind: str, runner: str) -> None:
		""" Keeps track of the conversation's running turn, and sends its queue at the turn's next step, or once it ended. """
		if kind == "prompt":
			self.busy[conversation_id] = runner
		elif kind in ("reply", "failed", "died"):
			self.busy.pop(conversation_id, None)
			self.stopping.discard(conversation_id)
		await self.took(conversation_id, kind)
		if kind in ("said", "tool", "reply", "failed", "died"):
			await self.release(conversation_id)

	async def forget_turns(self, runner: str) -> None:
		""" The turns a runner ran are lost with it. Their queues wait for it to come back, and go to whichever runner
		takes the conversations now if it does not within `grace`. """
		for conversation_id in [conversation for conversation, by in self.busy.items() if by == runner]:
			del self.busy[conversation_id]
			await self.took(conversation_id, "died")
			if self.queues.get(conversation_id) and conversation_id not in self.waits:
				self.waits[conversation_id] = asyncio.create_task(self.release_later(conversation_id))

	async def release_later(self, conversation_id: str) -> None:
		""" Once `grace` passed, tells the clients the runner is late, its queue still waiting for it. """
		await asyncio.sleep(self.grace)
		self.waits.pop(conversation_id, None)
		conversation = self.store.conversation(conversation_id)
		if conversation and conversation.runner not in self.runners:
			self.late.add(conversation_id)
			await self.tell_queue(conversation_id)
			self.copying.late(conversation_id)
		elif conversation_id not in self.busy:
			await self.release(conversation_id)

	async def resume_queues(self, runner: str) -> None:
		""" Sends a runner that came back the queues of the conversations it holds, which waited for it. """
		for conversation_id in list(self.queues):
			conversation = self.store.conversation(conversation_id)
			if conversation and conversation.runner == runner and conversation_id not in self.busy:
				if wait := self.waits.pop(conversation_id, None):
					wait.cancel()
				await self.release(conversation_id)

	async def release(self, conversation_id: str) -> None:
		""" Sends the prompts that waited for the conversation's turn, in the order they were sent. """
		waiting = self.queues.pop(conversation_id, [])
		if not waiting:
			return
		await self.tell_queue(conversation_id)
		for item in waiting:
			await self.prompt(conversation_id, item["text"], item["images"])

	async def hold(self, conversation_id: str, text: str, key: object) -> None:
		""" Shows a prompt a runner holds during a turn, such as one said to the PC, until its session takes it.
		Cancelled here, the runner is told to drop it by its `key`. """
		self.queued += 1
		self.held.setdefault(conversation_id, []).append({"id": self.queued, "text": text, "images": [], "held": True, "key": key})
		await self.tell_queue(conversation_id)

	async def took(self, conversation_id: str, kind: str) -> None:
		""" Drops the held prompts the session took: all of them once its turn ended, else the first one. """
		held = self.held.get(conversation_id)
		if not held or kind not in ("prompt", "reply", "failed", "died"):
			return
		if kind == "prompt":
			held.pop(0)
		else:
			held.clear()
		await self.tell_queue(conversation_id)

	async def unqueue(self, conversation_id: str, number: object) -> None:
		""" Drops a waiting prompt: from the hub's queue, or from the runner that holds it. """
		self.queues[conversation_id] = [item for item in self.queues.get(conversation_id, []) if item["id"] != number]
		held = self.held.get(conversation_id, [])
		for item in [item for item in held if item["id"] == number]:
			held.remove(item)
			if conversation := self.store.conversation(conversation_id):
				await self.tell_runner(conversation, {"kind": "unqueue", "conversation": conversation_id, "key": item["key"]})
		await self.tell_queue(conversation_id)

	async def enqueue(self, conversation_id: str, text: str, images: list[JsonDict]) -> None:
		""" Puts a prompt at the end of the conversation's queue, which the clients see. """
		self.queued += 1
		self.queues.setdefault(conversation_id, []).append({"id": self.queued, "text": text, "images": images})
		await self.tell_queue(conversation_id)

	async def tell_queue(self, conversation_id: str) -> None:
		""" Tells the clients the conversation's queue, and whether its runner is late: an emptied queue waits for it no more. """
		if not self.queues.get(conversation_id):
			self.late.discard(conversation_id)
			if wait := self.waits.pop(conversation_id, None):
				wait.cancel()
		items = self.queue_of(conversation_id)
		await self.broadcast({"kind": "queue", "conversation": conversation_id, "items": items, "late": conversation_id in self.late})

	def queue_of(self, conversation_id: str) -> list[JsonDict]:
		""" What a client is shown of a conversation's queue: each prompt's number, text, and how many pictures it carries. """
		waiting = self.held.get(conversation_id, []) + self.queues.get(conversation_id, [])
		return [
			{"id": item["id"], "text": item["text"], "images": len(item["images"]), "held": item.get("held", False)}
			for item in waiting
		]

	async def move(self, conversation: Conversation, runner: str) -> None:
		""" Hands a conversation that runs nothing to another machine, which starts a session told its history at its next prompt,
		or at once with the prompts that waited for the machine it leaves. The machine that held it forgets it,
		so that coming back there later starts afresh too. """
		if conversation.runner == runner or runner not in self.runners:
			return
		if conversation.id in self.busy:
			await self.broadcast({"kind": "error", "conversation": conversation.id, "text": "It runs a turn: move it once done."})
			return
		await self.carry(conversation, runner)
		conversation.runner = runner
		conversation.pinned = runner == "server"
		self.store.save(conversation)
		await self.broadcast({"kind": "conversation", **conversation.public()})
		await self.release(conversation.id)

	async def carry(self, conversation: Conversation, runner: str) -> bool:
		""" Hands a conversation to `runner`: with the copy of its session, which that machine then resumes whole, told what
		did not follow it, or else without, that machine starting a session told its history. The machine that held it forgets it.
		Says whether the copy went. """
		cwd = moved_folder(conversation.cwd, runner)
		moved = await self.copying.carry(conversation, runner, cwd)
		await self.tell_runner(conversation, {"kind": "forget", "conversation": conversation.id})
		conversation.cwd, conversation.session = cwd, str(moved["session"]) if moved else ""
		if moved:
			self.notices[conversation.id] = moved
		fields = {**(moved or {"from": conversation.runner, "runner": runner, "folder": cwd, "servers": []}), "whole": bool(moved)}
		number = self.store.add_event(conversation.id, "moved", fields)
		await self.broadcast({"kind": "event", "conversation": conversation.id, "id": number, "type": "moved", **fields})
		return moved is not None

	async def choose_model(self, conversation: Conversation, message: JsonDict) -> None:
		""" Keeps the model and effort the user picked for a conversation, which its next turn runs with.
		A conversation that runs a turn keeps its own, the clients told so again. """
		if conversation.id not in self.busy:
			choice = Choice.of(message)
			conversation.model, conversation.effort = choice.model, choice.effort
			self.store.save(conversation)
			picked = {"model": choice.model, "effort": choice.effort}
			await self.tell_runner(conversation, {"kind": "model", "conversation": conversation.id, **picked})
		await self.broadcast({"kind": "conversation", **conversation.public()})

	async def tell_runner(self, conversation: Conversation, message: JsonDict) -> None:
		""" Tells the runner that holds the conversation, when it is connected, what became of it. """
		await self.send_runner(conversation.runner, message)

	async def on_client_message(self, message: JsonDict) -> None:
		match message.get("kind"):
			case "prompt" if (conversation_id := message.get("conversation") or "") in self.busy or conversation_id in self.waits:
				await self.enqueue(conversation_id, message.get("text") or "", message.get("images") or [])
			case "prompt":
				conversation_id, text = message.get("conversation") or "", message.get("text") or ""
				await self.prompt(conversation_id, text, message.get("images"), message.get("runner") or "", Choice.of(message))
			case "unqueue":
				await self.unqueue(message["conversation"], message.get("id"))
			case "stop" if conversation := self.store.conversation(message["conversation"]):
				self.queues.pop(conversation.id, None)
				self.held.pop(conversation.id, None)
				await self.tell_queue(conversation.id)
				await self.tell_runner(conversation, {"kind": "stop", "conversation": conversation.id})
				# A terminal session, which no runner holds even on a machine that has one, is stopped by its next hook
				self.stopping.add(conversation.id)
			case "model" if conversation := self.store.conversation(message["conversation"]):
				await self.choose_model(conversation, message)
			case "new":
				conversation = self.store.create(message.get("title") or "")
				await self.broadcast({"kind": "conversation", **conversation.public()})
			case "rename" if conversation := self.store.conversation(message["conversation"]):
				conversation.title = message["title"].strip()
				self.store.save(conversation)
				await self.tell_runner(conversation, {"kind": "rename", "conversation": conversation.id, "title": conversation.title})
				await self.broadcast({"kind": "conversation", **conversation.public()})
			case "delete" if conversation := self.store.conversation(message["conversation"]):
				await self.tell_runner(conversation, {"kind": "forget", "conversation": conversation.id})
				self.drop(conversation.id)
				self.store.delete(conversation.id)
				await self.copying.delete(conversation.id)
				await self.broadcast({"kind": "deleted", "conversation": conversation.id})
			case "verdict":
				await self.verdict(message["conversation"], message["request"], bool(message["allowed"]), message.get("answers"))
			case "move" if (conversation := self.store.conversation(message["conversation"])) and message.get("runner"):
				await self.move(conversation, str(message["runner"]))
			case "context" if conversation := self.store.conversation(message["conversation"]):
				if known := self.contexts.get(conversation.id):
					await self.broadcast({"kind": "context", "conversation": conversation.id, **known})
				await self.tell_runner(conversation, {"kind": "context", "conversation": conversation.id})
			case "locate":
				await self.locate(message)
			case "matrix_set":
				await self.set_switch(message)
			case "voice" if "pc" in self.runners and (not message["conversation"] or self.speakable(message["conversation"])):
				await self.send_runner("pc", {"kind": "focus", "conversation": message["conversation"]})
			case _:
				LOG.warning("Unknown message from a client: %s", message.get("kind"))

	async def locate(self, message: JsonDict) -> None:
		""" Asks the PC where files dropped into a client's page lie, which the browser does not tell: none while it is away. """
		located: JsonDict = {"request": message.get("request"), "items": (message.get("items") or [])[:LOCATED]}
		if "pc" not in self.runners or not await self.send_runner("pc", {"kind": "locate", **located}):
			await self.broadcast({"kind": "located", "request": located["request"], "paths": []})

	def drop(self, conversation_id: str) -> None:
		""" Forgets the turn, queues and held prompts of a deleted conversation, so that no waiting queue brings it back. """
		self.busy.pop(conversation_id, None)
		self.queues.pop(conversation_id, None)
		self.held.pop(conversation_id, None)
		self.sent_pictures.pop(conversation_id, None)
		self.stopping.discard(conversation_id)
		self.contexts.pop(conversation_id, None)
		self.late.discard(conversation_id)
		if wait := self.waits.pop(conversation_id, None):
			wait.cancel()

	def speakable(self, conversation_id: str) -> bool:
		""" Whether the PC's voice may talk to a conversation: one the hub has, a child session taking typed messages only. """
		conversation = self.store.conversation(conversation_id)
		return conversation is not None and not conversation.child

	async def serve_client(self, socket: WebSocket, device: Device | None = None) -> None:
		""" Talks with a client until it goes away, telling it in its `hello` to renew a token that is a day old. """
		await socket.accept()
		self.clients.add(socket)
		try:
			renew = bool(device and self.store.lifetime and time.time() - device.issued > RENEW_S)
			await socket.send_json(self.hello() | {"renew": renew})
			while True:
				message = message_of(await socket.receive_text())
				if message is None:
					LOG.warning("Malformed message from a client, skipped")
				elif message["kind"] == "speak":
					self.listen(socket, str(message.get("conversation") or ""))
				else:
					await self.on_client_message(message)
		except SOCKET_ERRORS:
			pass
		finally:
			self.clients.discard(socket)
			self.listening.pop(socket, None)

	def listen(self, socket: WebSocket, conversation_id: str) -> None:
		""" Has the hub ready the sound of the conversation's replies for the client, none when empty. """
		if conversation_id and self.speaker:
			self.listening[socket] = conversation_id
		else:
			self.listening.pop(socket, None)

	def voice_of(self, number: int, text: str) -> asyncio.Task[bytes | None] | None:
		""" The sound of the reply numbered `number`, being made on a thread when it was not yet, so that no reply waits for it. """
		if self.speaker is None:
			return None
		if number not in self.voices:
			self.voices[number] = asyncio.create_task(self.say(self.speaker, text))
			for old in sorted(self.voices)[:-VOICES_KEPT]:
				del self.voices[old]
		return self.voices[number]

	async def say(self, speaker: Speaker, text: str) -> bytes | None:
		try:
			return await asyncio.to_thread(speaker, text)
		except Exception:
			LOG.exception("Could not say a reply")
			return None

	async def sound_of(self, conversation_id: str, number: int) -> bytes | None:
		""" The sound of a reply of the conversation, None when it cannot be said now, LookupError when there is no such reply. """
		event = self.store.event(number)
		if event is None or event["conversation"] != conversation_id or event["kind"] != "reply" or not event.get("text"):
			raise LookupError(number)
		task = self.voice_of(number, str(event["text"]))
		return await asyncio.shield(task) if task else None

	async def serve_runner(self, socket: WebSocket, name: str) -> None:
		""" Hands prompts to a runner and follows its events until it goes away. """
		await socket.accept()
		self.runners[name] = socket
		await socket.send_json(self.listing())
		await self.copying.connected(name)
		await self.broadcast({"kind": "runners", "runners": sorted(self.runners)})
		await self.resume_queues(name)
		try:
			while True:
				message = runner_message(await socket.receive_text())
				try:
					await self.on_runner_message(name, message)
				except (KeyError, TypeError, ValueError, AttributeError) as error:
					LOG.warning("Malformed message from the %s runner, skipped: %r", name, error)
		except WebSocketDisconnect:
			pass
		finally:
			# A handler cancelled as its connection drops still forgets the runner, and tells the clients
			leaving = asyncio.ensure_future(self.left(name, socket))
			self.leaving.add(leaving)
			leaving.add_done_callback(self.leaving.discard)
			await asyncio.shield(leaving)

	async def on_runner_message(self, name: str, message: JsonDict | None) -> None:
		if message is None:
			raise ValueError("not a message")
		if message.get("kind") == "event":
			await self.on_runner_event(name, message)
		elif message.get("kind") == "adopt":
			await self.adopt(name, message)
		elif message.get("kind") in ("copy", "uncopy", "mirror"):
			await self.on_copy_message(name, message)
		elif message.get("kind") == "child":
			await self.on_child(name, message)
		elif message.get("kind") in ("located", "matrix", "appearance", "agents") and name == "pc":
			await self.on_pc_message(message)
		elif message.get("kind") == "focus":
			self.voice = str(message.get("conversation") or "")
			await self.broadcast({"kind": "voice", "conversation": self.voice})

	async def on_pc_message(self, message: JsonDict) -> None:
		""" Handles what only the PC tells: the paths of dropped items, its tool matrix, her appearance and its agents' usage. """
		if message["kind"] == "located":
			await self.broadcast({"kind": "located", "request": message.get("request"), "paths": message.get("paths") or []})
		elif message["kind"] == "matrix":
			await self.on_matrix(message)
		elif message["kind"] == "appearance":
			await self.on_appearance(message)
		else:
			self.store.set_agents(message["agents"])

	async def on_copy_message(self, name: str, message: JsonDict) -> None:
		""" Hands a runner's message about the copies of its conversations to `copying`. """
		if message["kind"] == "copy":
			await self.copying.on_copy(name, message)
		elif message["kind"] == "uncopy":
			await self.copying.on_uncopy(name, message)
		else:
			await self.copying.on_mirror(name, message)

	async def left(self, name: str, socket: WebSocket) -> None:
		""" Forgets a runner that went away, with the turns it ran, and tells the clients. """
		if self.runners.get(name) is socket:
			del self.runners[name]
			await self.forget_turns(name)
			if name == "pc":
				self.voice = ""
				await self.broadcast({"kind": "voice", "conversation": ""})
		await self.broadcast({"kind": "runners", "runners": sorted(self.runners)})

	def machine_names(self) -> dict[str, str]:
		""" The names given to the machines in `machines`, read again each time so that a change shows on the next connection,
		none while the file is missing or malformed. """
		if not self.machines.exists():
			return {}
		try:
			names = tomllib.loads(self.machines.read_text(encoding="utf-8"))
		except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
			LOG.warning("Machine names not read from %s: %s", self.machines, error)
			return {}
		return {str(key): str(value) for key, value in names.items()}

	def hello(self) -> JsonDict:
		conversations = [conversation.public() for conversation in self.store.conversations()]
		return {
			"kind": "hello", "conversations": conversations, "runners": sorted(self.runners),
			"limits": self.limits, "voice": self.voice, "busy": sorted(self.busy), "machines": self.machine_names(),
			"speech": self.speaker is not None,
			"queues": {conversation: queue for conversation in {*self.queues, *self.held} if (queue := self.queue_of(conversation))},
			"late": sorted(self.late), "matrix": self.matrix, "appearance": self.appearance,
		}


# Functions
def read_matrix(path: Path) -> JsonDict | None:
	""" The copy of the PC's tool matrix the hub kept, None before the PC ever sent one or when it does not read. """
	try:
		matrix: object = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return None
	return cast(JsonDict, matrix) if isinstance(matrix, dict) else None


def notified_tool(message: JsonDict) -> str:
	""" The tool a permission request's notification names: an MCP tool by its readable name and its server.

	>>> notified_tool({"tool": "mcp__chat__send_message", "detail": {"tool": "Send message", "server": "chat"}})
	'Send message (chat)'
	>>> notified_tool({"tool": "Bash", "detail": {"tool": "Run a command", "server": ""}})
	'Bash'
	"""
	detail: JsonDict = message.get("detail") or {}
	if detail.get("server"):
		return f"{detail['tool']} ({detail['server']})"
	return str(message.get("tool", ""))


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


def import_entries(path: Path, entries: list[JsonDict], *, refresh: bool) -> int:
	""" What `Hub.import_conversations` keeps, on a connection of its own and a transaction per conversation,
	so that the hub goes on relaying meanwhile. """
	store = Store(path)
	try:
		added = 0
		for entry in entries:
			if existing := store.conversation(entry["id"]):
				added += refresh and extend(store, existing, entry)
				continue
			conversation = Conversation(
				entry["id"], title=entry.get("title", ""), runner=entry.get("runner", ""), session=entry.get("session", ""),
				updated=float(entry.get("updated") or time.time()), cwd=entry.get("cwd", ""),
			)
			store.save(conversation)
			store.add_events(conversation.id, [(event["kind"], {"text": event["text"]}) for event in entry.get("events", [])])
			added += 1
		return added
	finally:
		store.db.close()


def extend(store: Store, conversation: Conversation, entry: JsonDict) -> bool:
	""" Adds the prompts and replies of a transcript that follow those the hub has, when the hub's are where it starts:
	a conversation that went on elsewhere since is left as it is. Says whether it added any. """
	events = [event for event in store.events(conversation.id) if event["kind"] in ("prompt", "reply")]
	kept = [(event["kind"], event.get("text", "")) for event in events]
	fresh = [(event["kind"], event["text"]) for event in entry.get("events", [])]
	# A reply taken while its turn still ran is only a text of the turn: the transcript's own replaces it
	if kept and kept[-1][0] == "reply" and fresh[: len(kept) - 1] == kept[:-1] and fresh[len(kept) - 1 : len(kept)] != kept[-1:]:
		store.delete_event(events[-1]["id"])
		kept.pop()
	if len(fresh) <= len(kept) or fresh[: len(kept)] != kept:
		return False
	store.add_events(conversation.id, [(kind, {"text": text}) for kind, text in fresh[len(kept):]])
	conversation.updated = max(conversation.updated, float(entry.get("updated") or 0))
	store.save(conversation)
	return True


def follow_child(
	store: Store, conversation_id: str, start: int, events: list[JsonDict], sent: list[tuple[str, list[JsonDict]]],
) -> tuple[list[JsonDict], bool]:
	""" Keeps the steps of a child session that follow its `start` first ones, and gives those it added and whether it rewrote any.
	The steps the hub has are left, and from the first that differs, its own are replaced.
	A runner that tells steps after some the hub never had is ignored until it tells them all.
	A new prompt takes the pictures `sent` with it, which leave that list. """
	kept = store.events(conversation_id, skip=max(start - 1, 0))
	if start and not kept:
		return [], False
	kept = kept[1:] if start else kept
	same = 0
	while same < min(len(kept), len(events)) and step_of(kept[same]) == events[same]:
		same += 1

	replaced = kept[same:] if same < len(events) else []
	for event in replaced:
		store.delete_event(int(event["id"]))
	fresh = [event for event in events[same:] if event.get("kind") in KEPT]
	for event in [event for event in fresh if event["kind"] == "prompt"]:
		if match := next((each for each in sent if str(event.get("text", "")).startswith(each[0])), None):
			sent.remove(match)
			event["images"] = [store.keep_image(str(image["type"]), str(image["data"])) for image in match[1]]

	if replaced or len(fresh) > LIVE_STEPS:
		store.add_events(conversation_id, [(str(event["kind"]), fields_of(event)) for event in fresh])
		return fresh, True

	# Few steps go to the clients one by one, with the number the hub gave each
	numbers = [store.add_event(conversation_id, str(event["kind"]), fields_of(event)) for event in fresh]
	return [{**event, "id": number, "at": time.time()} for event, number in zip(fresh, numbers, strict=True)], False


def step_of(event: JsonDict) -> JsonDict:
	""" A step of a child session as its runner tells it, from one the hub keeps:
	without its number, its time and the pictures the hub gave it. """
	return {key: value for key, value in event.items() if key not in ("id", "at", "images")}


def fields_of(event: JsonDict) -> JsonDict:
	""" What the hub keeps of a step besides its kind. """
	return {key: value for key, value in event.items() if key not in ("id", "at", "kind")}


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


def push_service(endpoint: str) -> bool:
	""" Whether a subscription's endpoint is on a browser's push service, over https.

	>>> push_service("https://fcm.googleapis.com/fcm/send/abc"), push_service("https://web.push.apple.com/QG")
	(True, True)
	>>> push_service("https://10.8.0.1/x"), push_service("http://fcm.googleapis.com/x")
	(False, False)
	>>> push_service("https://fcm.googleapis.com.example.org/x"), push_service("https://evilpush.apple.com/x")
	(False, False)
	"""
	parts = urlsplit(endpoint)
	host = (parts.hostname or "").lower()
	return parts.scheme == "https" and any(host == service or host.endswith(f".{service}") for service in PUSH_SERVICES)


def readable(images: list[JsonDict]) -> list[JsonDict]:
	""" The pictures the hub keeps of those it is given: the first `IMAGES`, of a type it serves and at most `IMAGE_CHARS` long.

	>>> [image["type"] for image in readable([{"type": "image/png", "data": "iVBO"}, {"type": "image/tiff", "data": "SUkq"}])]
	['image/png']
	"""
	pictures = [image for image in images[:IMAGES] if image.get("type") in IMAGE_TYPES]
	return [image for image in pictures if len(str(image.get("data"))) <= IMAGE_CHARS]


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


def moved_folder(cwd: str, runner: str) -> str:
	r""" The folder a conversation works in once moved to `runner`: a drive of Windows and WSL's `/mnt` are the same folders,
	any other folder means nothing on another machine, which then works in her own.

	>>> moved_folder("D:/dev/site", "wsl"), moved_folder("/mnt/d/dev/site", "pc"), moved_folder("D:\\dev\\site", "pc")
	('/mnt/d/dev/site', 'D:/dev/site', 'D:/dev/site')
	>>> moved_folder("D:/dev/site", "server"), moved_folder("/home/me/site", "pc")
	('', '')
	"""
	folder = cwd.replace("\\", "/")
	drive = re.match(r"^([A-Za-z]):/(.*)$", folder)
	mounted = re.match(r"^/mnt/([a-z])/(.*)$", folder)

	if runner == "wsl" and drive:
		return f"/mnt/{drive[1].lower()}/{drive[2]}"
	if runner == "wsl" and mounted:
		return folder

	if runner == "pc" and mounted:
		return f"{mounted[1].upper()}:/{mounted[2]}"
	if runner == "pc" and drive:
		return folder
	return ""


def create_app(
	store: Store, networks: Iterable[str], ears: Transcriber | None = None, machines: Path = MACHINES,
	notifier: Notifier | None = None, speaker: Speaker | None = None,
) -> FastAPI:
	""" The hub's app, answering only devices of `networks` that show a token of the role each endpoint wants. """
	allowed = [ipaddress.ip_network(network) for network in networks]
	hub = Hub(store, machines)
	app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
	app.state.hub = hub

	def authorize(connection: HTTPConnection, role: str) -> Device | None:
		return device_of(store, connection, role, allowed)

	add_pages(app, hub)
	ears = hub.ears = ears or Ears()
	hub.renamed.extend(renamed for listener in (ears, speaker) if callable(renamed := getattr(listener, "rename", None)))
	add_ears(app, authorize, ears)
	add_files(app, authorize, store)
	add_terminals(app, authorize, hub)
	add_voice(app, authorize, hub, speaker)
	if notifier:
		hub.notifications = Notifications(store, notifier)
		add_notifications(app, authorize, store, notifier)
	hub.rename()

	@app.get("/api/images/{name}")
	async def image(name: str, connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		path = store.image(name)
		return FileResponse(path, headers={"Cache-Control": "private, max-age=31536000"}) if path else Response(status_code=404)

	@app.get("/api/conversations/{conversation_id}/events")
	async def events(conversation_id: str, connection: HTTPConnection, after: int = 0) -> Any:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return store.events(conversation_id, after)

	add_usage(app, store, authorize)
	add_tokens(app, store, authorize)

	@app.websocket("/ws/client")
	async def client(socket: WebSocket) -> None:
		if device := authorize(socket, "client"):
			await hub.serve_client(socket, device)
		else:
			# Closed before the handshake, a browser would only see a failed connection and never learn that its token is refused
			await socket.accept()
			await socket.close(UNAUTHORIZED)

	@app.websocket("/ws/runner")
	async def runner(socket: WebSocket) -> None:
		if device := authorize(socket, "runner"):
			await hub.serve_runner(socket, device.name)
		else:
			await socket.close(UNAUTHORIZED)

	return app


def add_usage(app: FastAPI, store: Store, authorize: Callable[[HTTPConnection, str], Device | None]) -> None:
	""" Serves what the turns used over the last days, which the PWA's consumption page shows. """
	@app.get("/api/usage")
	async def usage(connection: HTTPConnection, days: int = USAGE_DAYS) -> Any:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		days = min(max(days, 1), 366)
		return store.usage(time.time() - days * 86400) | {"days_shown": days, "heavy_context": HEAVY_CONTEXT}


def add_tokens(app: FastAPI, store: Store, authorize: Callable[[HTTPConnection, str], Device | None]) -> None:
	""" Where a client renews its token, the former one ending at once, or revokes it, as the PWA does when it forgets it. """
	@app.post("/api/token")
	async def renew(connection: HTTPConnection) -> JSONResponse:
		if (device := authorize(connection, "client")) is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		token = store.renew(device)
		expires = time.time() + store.lifetime if store.lifetime else 0
		return JSONResponse({"token": token, "expires": expires}, headers={"Cache-Control": "no-store"})

	@app.delete("/api/token")
	async def revoke(connection: HTTPConnection) -> Response:
		if (device := authorize(connection, "client")) is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		store.revoke(device.id)
		return Response(status_code=204)


def largest_png(ico: bytes) -> bytes:
	""" The largest image of an ICO when it is a PNG, as `skin.icon` writes them all, else nothing. """
	try:
		count = struct.unpack_from("<H", ico, 4)[0]
		entries = [struct.unpack_from("<BBBBHHII", ico, 6 + 16 * index) for index in range(count)]
	except struct.error:
		return b""
	# A width of 0 means 256 in an ICO directory
	*_, length, offset = max(entries, key=lambda entry: entry[0] or 256, default=(0, 0))
	image = ico[offset:offset + length]
	return image if image.startswith(b"\x89PNG\r\n\x1a\n") else b""


def add_pages(app: FastAPI, hub: Hub) -> None:
	""" Serves the PWA, with headers that let its page run only its own files and talk only to the hub.
	Its manifest and its icons `/face.png`, `/icon.png` and `/favicon.ico` take her name and face once the PC told them. """
	app.mount("/static", StaticFiles(directory=STATIC), name="static")

	@app.middleware("http")
	async def secure(request: Request, call_next: Callable[[Request], Awaitable[Response]]) -> Response:
		response = await call_next(request)
		response.headers.update(SECURITY_HEADERS)
		return response

	@app.get("/")
	async def index() -> FileResponse:
		return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

	@app.get("/manifest.webmanifest")
	async def manifest() -> JSONResponse:
		return JSONResponse(hub.manifest(), media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})

	@app.get("/face.png")
	async def face() -> Response:
		if (png := hub.face()) is None:
			return FileResponse(STATIC / "icon-192.png", headers={"Cache-Control": "no-cache"})
		return Response(png, media_type="image/png", headers={"Cache-Control": "no-cache"})

	@app.get("/favicon.ico")
	async def favicon() -> Response:
		if not hub.icon_file.exists():
			return await face()
		return FileResponse(hub.icon_file, media_type="image/x-icon", headers={"Cache-Control": "no-cache"})

	@app.get("/icon.png")
	async def disc() -> Response:
		if not hub.disc_file.exists():
			return await face()
		return FileResponse(hub.disc_file, media_type="image/png", headers={"Cache-Control": "no-cache"})

	@app.get("/sw.js")
	async def service_worker() -> FileResponse:
		# At the root, so that it controls the whole site
		return FileResponse(STATIC / "sw.js", media_type="text/javascript", headers={"Cache-Control": "no-cache"})


def add_terminals(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" What a terminal's token gives the hub, and nothing else: the hooks of its `claire` sessions, its past conversations. """

	@app.post("/api/hook")
	async def terminal_hook(request: Request) -> Response:
		return await hook_answer(hub, authorize(request, "terminal"), request)

	@app.post("/api/hook/{machine}")
	async def named_terminal_hook(machine: str, request: Request) -> Response:
		return await hook_answer(hub, authorize(request, "terminal"), request, machine)

	@app.post("/api/import")
	async def import_conversations(request: Request) -> Response:
		if not authorize(request, "terminal"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		body = await json_of(request, IMPORT_BYTES)
		if isinstance(body, Response):
			return body

		if not isinstance(entries := body.get("conversations"), list):
			return JSONResponse({"error": "no conversations"}, status_code=400)
		added = await hub.import_conversations(cast(list[JsonDict], entries), refresh=bool(body.get("refresh")))
		return JSONResponse({"added": added})


async def hook_answer(hub: Hub, device: Device | None, request: Request, named: str = "") -> Response:
	""" The answer to a hook of a terminal's sessions, on the machine its device is named after, which a path may only repeat:
	200 with the order to stop the turn, 204 for nothing, 403 for another machine or a conversation another machine holds. """
	if device is None:
		return JSONResponse({"error": "unauthorized"}, status_code=401)
	machine = machine_of(device)
	if named and named != machine:
		return JSONResponse({"error": f"this token posts for {machine}"}, status_code=403)

	event = await json_of(request, HOOK_BYTES)
	if isinstance(event, Response):
		return event
	try:
		answer = await hub.on_terminal_hook(machine, event)
	except PermissionError:
		return JSONResponse({"error": "another machine holds this conversation"}, status_code=403)
	return JSONResponse(answer) if answer else Response(status_code=204)


def add_voice(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub, speaker: Speaker | None) -> None:
	""" Serves the sound of a reply said in her voice, 404 without a voice or such a reply, 503 while it cannot be said. """
	hub.speaker = speaker

	@app.get(VOICE_URL)
	async def voice(conversation_id: str, number: int, connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		try:
			sound = await hub.sound_of(conversation_id, number) if hub.speaker else None
		except LookupError:
			return Response(status_code=404)
		if sound is None:
			return Response(status_code=404 if hub.speaker is None else 503)
		return Response(sound, media_type="audio/wav", headers={"Cache-Control": "private, max-age=3600"})


def add_ears(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], ears: Transcriber) -> None:
	""" Transcribes what a client recorded, on a thread, so that the hub goes on relaying the conversations meanwhile. """

	@app.post("/api/transcribe")
	async def transcribe(request: Request) -> JSONResponse:
		if not authorize(request, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		audio = await body_of(request, RECORDING_BYTES)
		if not audio:
			return JSONResponse({"error": "empty or too long"}, status_code=413)
		text, language = await asyncio.to_thread(ears, audio)
		return JSONResponse({"text": text, "language": language})


def add_files(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], store: Store) -> None:
	""" Keeps a file dropped for a conversation of the server, and answers its path there, which the client puts in its prompt.
	The hub never serves these files back. """

	@app.post("/api/files")
	async def upload(request: Request, name: str = "") -> JSONResponse:
		if not authorize(request, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		data = await body_of(request, FILE_BYTES)
		if data is None:
			return JSONResponse({"error": f"larger than {FILE_BYTES // 1_000_000} MB"}, status_code=413)
		try:
			path = await asyncio.to_thread(store.keep_file, name, data)
		except ValueError as error:
			return JSONResponse({"error": str(error)}, status_code=415)
		return JSONResponse({"path": str(path)})


def device_of(
	store: Store, connection: HTTPConnection, role: str, allowed: list[ipaddress.IPv4Network | ipaddress.IPv6Network],
) -> Device | None:
	""" The device a request comes from, None unless it comes from an allowed network with a token of `role`:
	in the `Authorization` header, or the `token` query parameter of a browser's WebSocket only, which cannot set headers. """
	if not connection.client or not inside(connection.client.host, allowed):
		return None
	token = connection.headers.get("authorization", "").removeprefix("Bearer ").strip()
	if not token and connection.scope["type"] == "websocket":
		token = connection.query_params.get("token", "")
	device = store.device(token) if token else None
	return device if device and device.role == role else None


def inside(host: str, allowed: list[ipaddress.IPv4Network | ipaddress.IPv6Network]) -> bool:
	""" Whether an address belongs to one of the allowed networks.

	>>> vpn = [ipaddress.ip_network("10.8.0.0/24")]
	>>> inside("10.8.0.6", vpn), inside("192.168.1.14", vpn), inside("testclient", vpn)
	(True, False, False)
	"""
	try:
		address = ipaddress.ip_address(host)
	except ValueError:
		return False
	return any(address in network for network in allowed)


def add_notifications(
	app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], store: Store, notifier: Notifier,
) -> None:
	""" Where a client's browser takes the hub's key, then subscribes to its notifications or ends them. """
	@app.get("/api/push/key")
	async def push_key(connection: HTTPConnection) -> JSONResponse:
		if authorize(connection, "client") is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return JSONResponse({"key": notifier.public_key})

	@app.post("/api/push")
	async def subscribe(request: Request) -> Response:
		if (device := authorize(request, "client")) is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		subscription = await json_of(request, PUSH_BYTES)
		if isinstance(subscription, Response):
			return subscription
		if not push_service(str(subscription.get("endpoint", ""))):
			return JSONResponse({"error": "not a push service"}, status_code=400)
		store.subscribe(device.id, subscription)
		return Response(status_code=204)

	@app.delete("/api/push")
	async def unsubscribe(request: Request) -> Response:
		if authorize(request, "client") is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		subscription = await json_of(request, PUSH_BYTES)
		if isinstance(subscription, Response):
			return subscription
		store.unsubscribe(str(subscription.get("endpoint", "")))
		return Response(status_code=204)


async def body_of(request: Request, limit: int) -> bytes | None:
	""" A request's body, None once it says or turns out to be longer than `limit` bytes, read no further then. """
	declared = request.headers.get("content-length", "")
	if declared.isdigit() and int(declared) > limit:
		return None
	body = bytearray()
	async for chunk in request.stream():
		body += chunk
		if len(body) > limit:
			return None
	return bytes(body)


async def json_of(request: Request, limit: int) -> JsonDict | Response:
	""" A request's body as a JSON object, or the answer to a body too long (413) or that is not one (400). """
	body = await body_of(request, limit)
	if body is None:
		return JSONResponse({"error": "too long"}, status_code=413)
	try:
		value: object = json.loads(body)
	except ValueError:
		value = None
	return cast(JsonDict, value) if isinstance(value, dict) else JSONResponse({"error": "not a JSON object"}, status_code=400)

