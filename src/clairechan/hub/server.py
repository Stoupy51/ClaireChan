""" The hub's web server: the clients (her PWA, her PC) and the runners connect over WebSockets, from the VPN or the home network.

A client sends `prompt` (`conversation`, empty for a new one, and `text`), `rename`, `delete`, `verdict`,
`move` (`conversation`, `runner`), which hands a conversation to another machine, `voice`, which has the PC's voice talk to one,
`context` (`conversation`), which asks what fills its context,
and `speak` (`conversation`, empty for none), the conversation whose replies it says aloud: the hub readies their Japanese sound,
served at `VOICE_URL`.
It is told `hello` (`conversations`, `runners`, `voice`, `speech`: whether the hub has a voice),
`conversation`, `deleted`, `event` (`conversation`, `id`, `type`), `runners`,
`voice` (the conversation the PC's voice talks to), `error`,
and `context` (`conversation`, the fields of `usage.breakdown` and `added`, the tokens gained since the measure before).
A runner, named after its device (`pc`, `server`), is sent `hub_protocol.to_runner` messages and tells `hub_protocol.to_hub` ones.
It sends `event` (`conversation`, `type`: `session`, `said`, `tool`, `asked`, `limits`, `context`, `reply`, `failed` or `died`),
`adopt`, `focus` and `child` (`conversation`, `title`, `state`, `session`, `cwd`, `start`, `events`):
a child session it started in the background, which clients see among the conversations with the steps it gained, and write to.
"""
# Imports
import asyncio
import contextlib
import ipaddress
import logging
import tomllib
from collections.abc import Callable, Iterable
from pathlib import Path

import msgspec
from fastapi import FastAPI, WebSocket
from starlette.requests import HTTPConnection
from stouputils.typing import JsonDict

from clairechan.hub import appearance, clients, imports, notifications, queues, runners, security, terminals, voice
from clairechan.hub.copying import Copying, Notifier as CopyNotifier
from clairechan.hub.ears import Ears, Transcriber, add_ears
from clairechan.hub.notifications import Notifications, Notifier
from clairechan.hub.store import Conversation, Device, Store
from clairechan.hub.voice import Speaker
from clairechan.hub_protocol import to_runner
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
MACHINES: Path = APP_DATA / "machines.toml"
""" The name the PWA shows for each machine, by its id (`pc`, `server`, `wsl`): `server = "Home server"`, one per line. """
GRACE: float = 45.0
""" How long the queue of a runner that is away waits for it quietly before the clients are told it is late.
Its prompts still wait there until it comes back, the conversation is moved by hand, or they are cancelled.
A restart of the PC's app takes 10 to 20 s, and its link tries again within 10 s.
45 s covers both with room for a slow start, and the user still hears of it within the minute. """


# Classes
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
		self.sent_pictures: dict[str, list[tuple[str, list[to_runner.Picture]]]] = {}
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
		self.matrix = appearance.read_matrix(appearance.matrix_file(self))
		""" The PC's tool matrix as it last told it, with when, shown read only while the PC is away. """
		self.appearance = appearance.read_matrix(appearance.appearance_file(self)) or {}
		""" Her name and face as the PC last told them, which the phones show, empty for Claire's. """
		self.renamed: list[Callable[[str], object]] = []
		""" What is told her name as the PC changes it, such as the hub's ears and its translator. """
		self.copying = Copying(self, store.path.parent / "copies")
		self.notices: dict[str, JsonDict] = {}
		""" What the session of each conversation that moved with its copy is told before its next prompt, by conversation. """
		self.ears: object = None
		""" The hub's ears, which take the PC's glossary and tell what Whisper wrote of a request Haiku corrected. """

	def notifier(self) -> CopyNotifier | None:
		return self.notifications

	async def broadcast(self, message: JsonDict) -> None:
		""" Tells every client, and the runners what becomes of the conversations, which the PC's voice lists and picks too:
		those two are handed to the runners as they are, which read them as `to_runner.Conversation` and `to_runner.Deleted`. """
		for client in list(self.clients):
			try:
				await client.send_json(message)
			except clients.SOCKET_ERRORS:
				self.clients.discard(client)
		if message["kind"] == "event" and self.notifications:
			self.notifications.on_event(message)
		if message["kind"] in ("conversation", "deleted"):
			for socket in list(self.runners.values()):
				with contextlib.suppress(*clients.SOCKET_ERRORS):
					await socket.send_json(message)

	async def send_runner(self, name: str, message: to_runner.Message) -> bool:
		""" Sends a connected runner a message, and says whether it went: the clients are told of a conversation's that did not. """
		socket = self.runners.get(name)
		if socket is None:
			return False
		try:
			await socket.send_text(to_runner.ENCODER.encode(message).decode())
		except clients.SOCKET_ERRORS as error:
			LOG.warning("Runner %s unreachable: %s", name, error)
			match message:
				case to_runner.About(conversation=conversation) if conversation:
					await self.broadcast({"kind": "error", "conversation": conversation, "text": f"The {name} runner is unreachable."})
				case _:
					pass
			return False
		return True

	def listing(self) -> to_runner.Conversations:
		""" The conversations, as a runner is told them when it connects. """
		return to_runner.Conversations(
			conversations=[msgspec.convert(conversation.public(), to_runner.Listed) for conversation in self.store.conversations()],
		)

	async def tell_runner(self, conversation: Conversation, message: to_runner.Message) -> None:
		""" Tells the runner that holds the conversation, when it is connected, what became of it. """
		await self.send_runner(conversation.runner, message)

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
			"queues": {
				conversation: queue for conversation in {*self.queues, *self.held} if (queue := queues.queue_of(self, conversation))
			},
			"late": sorted(self.late), "matrix": self.matrix, "appearance": self.appearance,
		}


# Functions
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
		return security.device_of(store, connection, role, allowed)

	security.add_headers(app)
	appearance.add_pages(app, hub)
	ears = hub.ears = ears or Ears()
	hub.renamed.extend(renamed for listener in (ears, speaker) if callable(renamed := getattr(listener, "rename", None)))
	add_ears(app, authorize, ears)
	clients.add_files(app, authorize, store)
	terminals.add_terminals(app, authorize, hub)
	imports.add_imports(app, authorize, hub)
	voice.add_voice(app, authorize, hub, speaker)
	if notifier:
		hub.notifications = Notifications(store, notifier)
		notifications.add_notifications(app, authorize, store, notifier)
	appearance.rename(hub)

	clients.add_clients(app, authorize, hub)
	clients.add_usage(app, store, authorize)
	security.add_tokens(app, store, authorize)
	runners.add_runners(app, authorize, hub)
	return app

