""" The hub's web server: the clients (her PWA, her PC) and the runners connect over WebSockets, from the VPN or the home network.

A client tells the hub the `from_client` messages and is told the `to_client` ones. Of those it sends, `speak` names the conversation
whose replies it says aloud: the hub readies their Japanese sound, served at `VOICE_URL`.
A runner, named after its device (`pc`, `server`), is sent `hub_protocol.to_runner` messages and tells `hub_protocol.to_hub` ones.
Among them, `child` is a sister session it started in the background, which clients see among the conversations
with the steps it gained, and write to.
"""
# Imports
import asyncio
import contextlib
import functools
import ipaddress
import json
import logging
import math
import time
import tomllib
import weakref
from collections.abc import AsyncGenerator, Callable, Iterable
from pathlib import Path

from fastapi import FastAPI, WebSocket
from starlette.requests import HTTPConnection
from stouputils.typing import JsonDict

from clairechan.hub import (
	accounts,
	appearance,
	calls,
	clients,
	from_client,
	imports,
	live_view,
	maps,
	mcp,
	notifications,
	pc_ears,
	queues,
	resume,
	runners,
	security,
	shell_tasks,
	terminals,
	to_client,
	videos,
	voice,
)
from clairechan.hub.copying import Copying, Notifier as CopyNotifier
from clairechan.hub.ears import Ears, Transcriber, add_ears
from clairechan.hub.notifications import Notifications, Notifier
from clairechan.hub.store import Conversation, Device, Store
from clairechan.hub.store.session_messages import SessionMessage
from clairechan.hub.voice import Speaker
from clairechan.hub_protocol import PROTOCOL, to_hub, to_runner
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
LIMITS_EVERY_S: float = 60.0
""" How long the plan limits the PC last read stay current for a client that connects: each read starts a program there. """


# Classes
class Hub:
	""" Who is connected, and what goes where. """
	notifications: Notifications | None = None
	""" Set when the hub can send Web Push notifications. """
	speaker: Speaker | None = None
	""" Set when the hub says replies in her voice. """
	loop: asyncio.AbstractEventLoop
	""" The loop that owns what the hub keeps, set as it starts to serve: another thread asks through it. """

	def __init__(self, store: Store, machines: Path = MACHINES) -> None:
		self.store = store
		self.machines = machines
		self.runners: dict[str, WebSocket] = {}
		self.clients: set[WebSocket] = set()
		self.sign_ins: dict[WebSocket, tuple[str, str]] = {}
		""" One login per client, with its runner and a nonce. Codes never enter history or broadcasts. """
		self.limits: dict[str, to_client.Limit] = {}
		""" What each account last told of its limits, by its name. """
		self.limits_asked = -math.inf
		""" When a client's connection last had the PC read the limits again, in `time.monotonic` seconds. """
		self.accounts: dict[str, to_hub.Accounts] = {}
		""" The accounts each connected runner's new conversations may go to, by runner. """
		self.preferred = accounts.read_preferred(self)
		""" The account the user picked for new conversations, empty for each runner's first. """
		self.voice = ""
		""" The conversation the PC's voice talks to, which its push to talk goes to, while the PC is connected. """
		self.busy: dict[str, str] = {}
		""" The runner that runs each conversation's turn, between a prompt and its reply, even once it went elsewhere. """
		self.after_turn: set[str] = set()
		""" Conversations whose queued prompts go once the turn ended: they need other settings, or interrupt it. """
		self.switched: set[str] = set()
		""" Conversations put on an account of the other provider, whose next prompt goes with the pictures of their history. """
		self.grace = GRACE
		self.waits: dict[str, asyncio.Task[None]] = {}
		""" The queues waiting for their runner to come back, by conversation. """
		self.leaving: set[asyncio.Future[None]] = set()
		""" The runners being forgotten, kept until done even when their handler is cancelled. """
		self.queues: dict[str, list[queues.Waiting]] = {}
		""" The prompts sent while their conversation's turn runs, by conversation: shown at the bottom of its thread,
		which the user may still cancel, until the turn's next step takes them, as Claude Code does with what is typed. """
		self.stopping: set[str] = set()
		""" The conversations whose turn the phone stopped, which a terminal session is told by its next hook. """
		self.held: dict[str, list[queues.Held]] = {}
		""" The prompts a runner gave its session during a turn, shown until the session takes them. """
		self.sent_pictures: dict[str, list[tuple[str, list[to_runner.Picture]]]] = {}
		""" The pictures sent to a sister session, with how its prompt will start, until that prompt comes back. """
		self.once_released: dict[str, from_client.Move | from_client.Model] = {}
		""" What the user asked of a sister session that only a conversation takes, done once its machine made it one. """
		self.queued = 0
		""" The number of the last prompt put in a queue. """
		self.late: set[str] = set()
		""" The conversations whose queue waited `grace` for their runner, which is still away. """
		self.listening: dict[WebSocket, str] = {}
		""" The conversation each client says the replies of aloud. """
		self.voices: dict[int, asyncio.Task[bytes | None]] = {}
		""" The sounds of the last replies, by event, ready or being made. """
		self.contexts: dict[str, to_client.Context] = {}
		""" What last filled each conversation's context, as its runner told it. """
		self.live: dict[str, to_hub.Live] = {}
		""" How far each conversation's turn is, as its runner last told it. """
		self.written: list[SessionMessage] | None = None
		""" What the sessions wrote to one another, as the live view last read it: None once a step that may hold a message came. """
		self.asked: dict[str, asyncio.Future[to_hub.Tasks | to_hub.Transcribed]] = {}
		""" The answers waited for of the runners asked for background commands or for the words of a dictation, by request. """
		self.videos: weakref.WeakValueDictionary[str, asyncio.Queue[to_hub.VideoPiece]] = weakref.WeakValueDictionary()
		""" The pieces of the videos the runners send, by request, kept while a client's answer reads them. """
		self.matrix = appearance.read(appearance.matrix_file(self), to_client.Switches)
		""" The PC's tool matrix as it last told it, with when, shown read only while the PC is away. """
		self.pc_tools = appearance.read(mcp.pc_tools_file(self), list[dict[str, object]]) or []
		""" The tools the PC lets the other machines call, as it last told them. """
		self.appearance = appearance.read(appearance.appearance_file(self), to_client.Look) or to_client.Look()
		""" Her name and face as the PC last told them, which the phones show, empty for Claire's. """
		self.renamed: list[Callable[[str], object]] = []
		""" What is told her name as the PC changes it, such as the hub's ears and its translator. """
		self.copying = Copying(self, store.path.parent / "copies")
		self.notices: dict[str, JsonDict] = {}
		""" What the session of each conversation that moved with its copy is told before its next prompt, by conversation. """
		self.calls: dict[str, calls.Call] = {}
		""" The voice calls, by conversation. """
		self.ears: object = None
		""" The hub's ears, which take the PC's glossary and tell what Parakeet wrote of a request Haiku corrected. """

	def notifier(self) -> CopyNotifier | None:
		return self.notifications

	async def working(self, runner: str) -> bool:
		""" Whether a restart would cut a voice call, a turn of this runner, or a command a conversation left in the background.
		A sister session, which may work for days, holds no restart back. """
		return bool(self.calls) or runner in self.busy.values() or any(
			live.tasks and (conversation := self.store.conversation(name)) and conversation.runner == runner and not conversation.child
			for name, live in self.live.items()
		)

	def limits_due(self) -> bool:
		""" Whether the PC is to read the plan limits again for a client that connects, at most each `LIMITS_EVERY_S`. """
		if time.monotonic() - self.limits_asked < LIMITS_EVERY_S:
			return False
		self.limits_asked = time.monotonic()
		return True

	async def broadcast(self, message: to_client.Message) -> None:
		""" Tells every client, and the runners what becomes of the conversations, which the PC's voice lists and picks too:
		those two are handed to the runners as they are. """
		text = to_client.encode(message)
		for client in list(self.clients):
			try:
				await client.send_text(text)
			except clients.SOCKET_ERRORS:
				self.clients.discard(client)
		match message:
			case to_runner.Conversation() | to_runner.Deleted():
				for socket in list(self.runners.values()):
					with contextlib.suppress(*clients.SOCKET_ERRORS):
						await socket.send_text(text)
			case to_client.Event(conversation=conversation, event=event) if call := self.calls.get(conversation):
				call.on_event(event)
			case _:
				pass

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
					await self.broadcast(to_client.Error(conversation=conversation, text=f"The {name} runner is unreachable."))
				case _:
					pass
			return False
		return True

	def listing(self) -> to_runner.Conversations:
		""" The conversations, as a runner is told them when it connects. """
		return to_runner.Conversations(conversations=[conversation.public() for conversation in self.store.conversations()])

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

	async def name_machine(self, machine: str, name: str) -> None:
		""" Writes a machine's new name in `machines`, its id back when the name is empty, and tells every client. """
		names = self.machine_names() | {machine: name.strip()}
		# A JSON string is a valid TOML basic string, quoted keys included
		lines = [f"{json.dumps(key)} = {json.dumps(value)}\n" for key, value in names.items() if value]
		self.machines.write_text("".join(lines), encoding="utf-8")
		await self.broadcast(to_client.Machines(machines=self.machine_names()))

	def hello(self) -> to_client.Hello:
		return to_client.Hello(
			conversations=[conversation.public() for conversation in self.store.conversations()], runners=sorted(self.runners),
			limits=self.limits, voice=self.voice, busy=sorted(self.busy), machines=self.machine_names(),
			speech=self.speaker is not None,
			queues={
				conversation: queue for conversation in {*self.queues, *self.held} if (queue := queues.queue_of(self, conversation))
			},
			late=sorted(self.late), matrix=self.matrix, appearance=self.appearance, accounts=accounts.listed(self), protocol=PROTOCOL,
			live=self.live, works=self.store.works(),
		)


# Functions
def create_app(
	store: Store, networks: Iterable[str], ears: Transcriber | None = None, machines: Path = MACHINES,
	notifier: Notifier | None = None, speaker: Speaker | None = None, phone: calls.Phone | None = None,
) -> FastAPI:
	""" The hub's app, answering only devices of `networks` that show a token of the role each endpoint wants. """
	allowed = [ipaddress.ip_network(network) for network in networks]
	hub = Hub(store, machines)

	@contextlib.asynccontextmanager
	async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
		hub.loop = asyncio.get_running_loop()
		following = asyncio.create_task(resume.follow(hub))
		yield
		following.cancel()

	app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
	app.state.hub = hub

	def authorize(connection: HTTPConnection, role: str) -> Device | None:
		return security.device_of(store, connection, role, allowed)

	security.add_headers(app)
	appearance.add_pages(app, hub)
	ears = hub.ears = ears or Ears()
	hub.renamed.extend(renamed for listener in (ears, speaker) if callable(renamed := getattr(listener, "rename", None)))
	add_ears(app, authorize, ears, functools.partial(pc_ears.written, hub))
	calls.add_calls(app, authorize, hub, ears, phone)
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
	shell_tasks.add_tasks(app, authorize, hub)
	videos.add_videos(app, authorize, hub, allowed)
	maps.add_maps(app, authorize, hub)
	maps.add_edits(app, authorize, hub)
	maps.add_attachments(app, authorize, hub)
	live_view.add_live_view(app, authorize, hub)
	security.add_tokens(app, store, authorize)
	runners.add_runners(app, authorize, hub)
	return app

