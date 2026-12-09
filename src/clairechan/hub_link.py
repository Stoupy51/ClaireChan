""" The PC app's core as the hub's `pc` runner, while `runner.token` exists: the conversations the phone sends run in her own
sessions, with her tools, her avatar and her voice, and what every conversation does, spoken ones included, is told to the hub. """
# Imports
import asyncio
import concurrent.futures
import json
import logging
import math
import os
import queue
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, cast

import stouputils as stp
from PySide6.QtCore import QObject, Signal
from stouputils.typing import JsonDict

from clairechan.app.sessions.prompt import with_pictures
from clairechan.app.sessions.session import Session
from clairechan.claude_code import PROBE_FLAGS, PROJECTS, Choice, effort, hooks, panels, stream, transcripts
from clairechan.conversations import usage_log
from clairechan.conversations.copies import Copier, Copies, Rules, Sent, lower_priority
from clairechan.conversations.registry import Conversation, Registry, folder_of
from clairechan.explorer import locate_shown
from clairechan.hub_protocol.connection import Socket, images_of, serve
from clairechan.hub_protocol.events import COMPACTED, STOPPED, asked_of, branch_of, outcome_of, place_of, shortened, usage_of
from clairechan.link import PEER
from clairechan.paths import APP_DATA

if TYPE_CHECKING:
	# Imported at run time, its audio libraries set COM's thread mode before `voice.mixer` can, and the app fails to start
	from clairechan.voice.listener import Listener

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
MACHINE: str = "pc"
TRANSCRIPT_WAIT_S: float = 10.0
""" How long the end of a remote control turn may take to reach its transcript after its Stop hook, before it is read as it is. """
TRANSCRIPT_POLL_S: float = 0.5
LIMITS_EVERY_S: float = 300.0
""" How long the plan's limits read from `/usage` stay current, each read starting a `claude` for a few seconds. """
""" The runner name of the PC, which its token was paired with, and which the hub prefers while it is connected. """
CHILD_PREFIX: str = "child-"
""" Put before the id `claude --bg` gives a child session to make its conversation's id on the hub. """
LOCAL: Path = Path(os.environ["LOCALAPPDATA"]) / "ClaireChan" if os.environ.get("LOCALAPPDATA") else APP_DATA
""" Where the PC keeps what only it needs: never in a roaming profile or in a folder synchronized elsewhere. """
SEND_WAIT_S: float = 60.0


# Classes
@stp.inheritable
class HubLink(QObject):
	""" The connection to the hub, kept on a thread of its own, its messages relayed to the Qt thread. """
	received = Signal(dict)
	opened = Signal()
	""" The connection opened, again after it was lost: the time to tell the hub which conversations the PC holds. """

	def __init__(self, token: str, url: str, rules: Rules | None = None, local: Path = LOCAL) -> None:
		super().__init__()
		self.token, self.url = token, url
		self.machine = MACHINE
		self.socket: Socket | None = None
		self.loop: asyncio.AbstractEventLoop | None = None
		self.copier = Copier(rules or Rules())
		self.mirror = Copies(local / "mirror")
		""" The copies of the conversations the other machines hold, which the PC resumes when one of them fails. """
		self.carried = Copies(local / "carried")
		""" Where the copy of a conversation that moves to the PC is put together before its session takes it. """
		self.waiting: queue.Queue[tuple[str, Path, str]] = queue.Queue()
		""" The conversations whose copy on the hub is to be brought up to date, with their transcript and folder. """
		self.copying: threading.Thread | None = None

	def start(self) -> None:
		threading.Thread(target=lambda: asyncio.run(serve(self, self.url, self.token)), daemon=True, name="hub").start()

	async def connected(self) -> None:
		self.loop = asyncio.get_running_loop()
		self.copier.lost()
		if self.socket:
			held = await asyncio.to_thread(lambda: self.mirror.held(self.mirror.conversations()))
			await self.socket.send(json.dumps({"kind": "mirror", "held": held}))
		self.opened.emit()

	async def handle(self, message: dict[str, object]) -> None:
		if self.copier.on_message(message) or await self.keep(message):
			return
		if message.get("kind") == "locate" and self.socket:
			# Answered here, off the Qt thread, as File Explorer takes about a second to tell what it shows
			items = [cast(JsonDict, item) for item in cast(list[object], message.get("items") or []) if isinstance(item, dict)]
			paths = await asyncio.to_thread(locate_shown, items)
			await self.socket.send(json.dumps({"kind": "located", "request": message.get("request"), "paths": paths}))
			return
		self.received.emit(message)

	async def keep(self, message: dict[str, object]) -> bool:
		""" Keeps here, off the Qt thread, the copies the hub sends: of a conversation another machine holds (`copy`, `uncopy`),
		or of one that moves to the PC (`carry`), put where her session resumes it once whole (`carried`). Says whether it was one. """
		conversation = str(message.get("conversation", ""))
		match message.get("kind"):
			case "copy":
				await asyncio.to_thread(self.mirror.write, "hub", message)
			case "uncopy":
				await asyncio.to_thread(self.mirror.delete, conversation)
			case "carry":
				await asyncio.to_thread(self.carried.write, "hub", message)
			case "carried":
				# Put in place before the Qt thread is told, which the prompt that follows reaches after
				if folder := await asyncio.to_thread(self.carried.files, conversation):
					where = Path(str(message.get("cwd") or "")) if message.get("cwd") else Path.home()
					await asyncio.to_thread(transcripts.place, str(message["session"]), folder, PROJECTS, where)
					self.copier.sent[conversation] = Sent(sizes=await asyncio.to_thread(self.carried.sizes, conversation))
					await asyncio.to_thread(self.carried.delete, conversation)
					self.received.emit(message)
			case _:
				return False
		return True

	def copy_later(self, conversation: str, transcript: Path, cwd: str = "") -> None:
		""" Has the hub's copy of a conversation brought up to date, on a thread of its own at a low priority. """
		self.waiting.put((conversation, transcript, cwd))
		if self.copying is None or not self.copying.is_alive():
			self.copying = threading.Thread(target=self.copy_waiting, daemon=True, name="copies")
			self.copying.start()

	def copy_waiting(self) -> None:
		lower_priority()
		while True:
			try:
				conversation, transcript, cwd = self.waiting.get(timeout=SEND_WAIT_S)
			except queue.Empty:
				return
			self.copier.known.wait()
			for piece in self.copier.pieces(conversation, transcript, cwd):
				if not self.send_now(piece):
					self.copier.lost()
					break

	def send_now(self, message: JsonDict) -> bool:
		""" Sends the hub a message from a thread other than the connection's, and says whether it went. """
		socket, loop = self.socket, self.loop
		if socket is None or loop is None:
			return False
		try:
			asyncio.run_coroutine_threadsafe(socket.send(json.dumps(message)), loop).result(SEND_WAIT_S)
		except (OSError, TimeoutError, concurrent.futures.CancelledError) as error:
			LOG.warning("A copy's piece could not reach the hub: %s", error)
			return False
		return True

	def send(self, kind: str, **fields: object) -> None:
		""" Sends a message from any thread, dropped while the hub is out of reach: it keeps its own history. """
		if self.socket and self.loop:
			asyncio.run_coroutine_threadsafe(self.socket.send(json.dumps({"kind": kind, **fields})), self.loop)

	def tell(self, conversation: str, kind: str, **fields: object) -> None:
		self.send("event", conversation=conversation, type=kind, **fields)


class Core(Protocol):
	""" What the bridge needs of the app's core. """
	registry: Registry
	sessions: dict[str, Session]
	listener: Listener
	permissions: dict[int, tuple[Session, str, JsonDict]]

	def session_of(self, conversation: Conversation) -> Session: ...

	def on_verdict(self, number: int, allowed: bool | None, answers: JsonDict | None = None) -> None: ...

	def forget(self, conversation_id: str) -> None: ...

	def drop(self, session: Session) -> None: ...

	def listen_to(self, conversation: Conversation) -> None: ...

	def detach(self) -> None: ...

	def matrix_tree(self) -> JsonDict: ...

	def appearance(self) -> JsonDict: ...

	def set_switch(self, path: str, on: bool) -> None: ...


@stp.inheritable
class HubBridge(QObject):
	""" Carries out in her sessions what the hub asks of the PC, and tells the hub what her conversations do. """
	settled = Signal(int)
	""" A permission request her face asks was answered on another device: the number her face was given. """

	def __init__(self, link: HubLink, core: Core) -> None:
		super().__init__()
		self.link, self.core = link, core
		self.from_hub: dict[str, list[str]] = {}
		""" The prompts the hub sent each conversation, whose turns it already knows of. """
		self.remote: set[str] = set()
		""" The conversations whose running turn came from the hub. """
		self.told: set[str] = set()
		""" The conversations whose session here was told their history. """
		self.known: dict[str, JsonDict] = {}
		""" The hub's conversations, by their id, as it tells them: the PC's voice lists and picks them too. """
		self.held: dict[str, list[tuple[int, str]]] = {}
		""" The prompts said during each conversation's turn, by their number, kept until the turn's next step. """
		self.written: dict[str, list[tuple[str, str]]] = {}
		""" The prompts the app wrote itself into each conversation, with who wrote them, until their turn starts. """
		self.saying: dict[str, str] = {}
		""" What the messages still being written said so far, by their id. """
		self.numbers = 0
		self.limits_read: dict[str, float] = {}
		""" When each account's limits were last read from `/usage`, in `time.monotonic` seconds, by its name. """
		self.voice = ""
		""" The conversation the hub was last told her voice talks to, empty while it is blank. """
		self.child_sessions: dict[str, JsonDict] = {}
		""" What the hub was last told of each child session, by its conversation's id, told again when the connection opens. """
		link.received.connect(self.on_message)
		link.opened.connect(self.adopt_all)

	def on_message(self, message: JsonDict) -> None:
		conversation_id = str(message.get("conversation", ""))
		match message.get("kind"):
			case "prompt":
				title, session, cwd = (str(message.get(key) or "") for key in ("title", "session", "cwd"))
				conversation = self.core.registry.adopt(conversation_id, title, session, cwd)
				text, history = str(message["text"]), str(message.get("history") or "")
				self.choose(conversation, message)
				session = self.core.session_of(conversation)
				# One back from another machine, or that its session does not resume, such as a phone's, is told what was said
				if history and (message.get("moved") or (not resumes(session) and conversation_id not in self.told)):
					text = history + text
				elif resumes(session) and (notice := str(message.get("notice") or "")):
					text = notice + text
				self.told.add(conversation_id)
				self.from_hub.setdefault(conversation_id, []).append(text)
				session.send(text, images_of(message))
			case "child_prompt":
				text = with_pictures(str(message["text"]), images_of(message))
				PEER.send("tell_child", id=conversation_id.removeprefix(CHILD_PREFIX), text=text)
			case "model" if conversation := self.core.registry.get(conversation_id):
				self.choose(conversation, message)
			case "verdict":
				self.on_verdict(conversation_id, str(message["request"]), bool(message["allowed"]), message.get("answers"))
			case "rename" if conversation := self.core.registry.get(conversation_id):
				conversation.title = str(message["title"])
				self.core.registry.save()
			case "forget":
				self.told.discard(conversation_id)
				self.core.forget(conversation_id)
			case "focus" if not conversation_id:
				self.core.detach()
			case "focus" if conversation := self.core.registry.get(conversation_id) or self.taken(conversation_id):
				self.core.listen_to(conversation)
			case "conversations" | "conversation" | "copy_wanted" | "carried":
				self.on_copies(message)
			case "deleted":
				self.known.pop(conversation_id, None)
				self.child_sessions.pop(conversation_id, None)
			case "stop" if conversation := self.core.registry.get(conversation_id):
				self.held.pop(conversation_id, None)
				session = self.core.session_of(conversation)
				# A turn the hub still thinks runs, though it ended without telling it, is ended there at once
				if session.occupied:
					session.stop()
				else:
					self.on_stopped(conversation)
			case "context":
				self.measure(conversation_id)
			case "matrix_set":
				self.core.set_switch(str(message["path"]), bool(message["on"]))
			case "unqueue":
				held = self.held.get(conversation_id, [])
				self.held[conversation_id] = [(number, text) for number, text in held if number != message.get("key")]
			case _:
				pass

	def on_copies(self, message: JsonDict) -> None:
		""" Follows the hub's list of conversations, has the copies it asks for brought up to date, and makes the PC's
		a conversation that moved to it with its copy, which her session resumes. """
		conversation_id = str(message.get("conversation", ""))
		match message.get("kind"):
			case "conversations":
				self.known = {str(entry["id"]): entry for entry in message["conversations"]}
				for entry in self.known.values():
					self.copy_terminal(entry)
			case "conversation":
				self.known[str(message["id"])] = {key: value for key, value in message.items() if key != "kind"}
			case "copy_wanted":
				self.copy(conversation_id)
			case _:
				session, cwd = str(message["session"]), str(message.get("cwd") or "")
				title = str(self.known.get(conversation_id, {}).get("title") or "")
				conversation = self.core.registry.adopt(conversation_id, title, session, cwd)
				conversation.session, conversation.cwd = session, cwd
				self.core.registry.save()

	def copy(self, conversation_id: str) -> None:
		""" Has the hub's copy of a conversation the PC holds brought up to date: one of hers, a child session's or a terminal's. """
		conversation = self.core.registry.get(conversation_id)
		child = self.child_sessions.get(conversation_id, {})
		session = (conversation.session if conversation else "") or str(child.get("session") or "") or conversation_id
		live = self.core.sessions.get(conversation_id)
		found = transcripts.sessions(session, live.account.projects if live else None) or transcripts.sessions(session)
		cwd = (conversation.cwd if conversation else "") or str(child.get("cwd") or "")
		cwd = cwd or str(self.known.get(conversation_id, {}).get("cwd") or "")
		if found:
			self.link.copy_later(conversation_id, found[0], cwd)

	def copy_terminal(self, entry: JsonDict) -> None:
		""" Has the hub's copy of a session started in a terminal of the PC brought up to date, which her app follows nowhere else. """
		conversation_id = str(entry["id"])
		if entry.get("runner") == MACHINE and not entry.get("child") and not self.core.registry.get(conversation_id):
			self.copy(conversation_id)

	def choose(self, conversation: Conversation, message: JsonDict) -> None:
		""" Keeps the model and effort picked on the hub. A session started with others is closed once it runs nothing,
		the next prompt starting it again with these. """
		choice = Choice.of(message)
		if choice != conversation.choice:
			conversation.model, conversation.effort = choice.model, choice.effort
			self.core.registry.save()
		if (session := self.core.sessions.get(conversation.id)) and session.choice != choice and not session.occupied:
			self.core.drop(session)

	def measure(self, conversation_id: str) -> None:
		""" Has the conversation's running session tell what fills its context. """
		if session := self.core.sessions.get(conversation_id):
			session.measure()

	def on_verdict(self, conversation_id: str, request: str, allowed: bool, answers: JsonDict | None) -> None:
		""" Answers a permission request from another device, and has her face stop asking it. """
		for number, (session, asked, _tool_input) in list(self.core.permissions.items()):
			if session.conversation.id == conversation_id and asked == request:
				self.core.on_verdict(number, allowed, answers)
				self.settled.emit(number)

	def others(self) -> list[JsonDict]:
		""" The hub's conversations that are not the PC's yet, the last used first. """
		return sorted(
			(entry for entry in self.known.values() if not entry.get("child") and not self.core.registry.get(str(entry["id"]))),
			key=lambda entry: -float(entry.get("updated") or 0),
		)

	def taken(self, conversation_id: str) -> Conversation | None:
		""" A conversation of the hub, made the PC's, None when the hub never told it. """
		return self.take(entry) if (entry := self.known.get(conversation_id)) else None

	def take(self, entry: JsonDict) -> Conversation:
		""" A conversation of the hub, made the PC's: its session and folder kept, so that it resumes where it ran. """
		conversation = self.core.registry.adopt(
			str(entry["id"]), str(entry.get("title") or ""), str(entry.get("session") or ""), str(entry.get("cwd") or ""),
		)
		self.choose(conversation, entry)
		return conversation

	def take_back(self, conversation: Conversation) -> None:
		""" Readies a conversation another machine holds for the prompt the PC is about to send it, as a move to the PC would:
		the copy of it the hub passed on put where her session resumes it, when it holds more than the PC's own transcript,
		the session started again if it ran, and the PC's files sent whole to the hub from then on. """
		live = self.core.sessions.get(conversation.id)
		if self.known.get(conversation.id, {}).get("runner") in (None, "", MACHINE) or (live and live.occupied):
			return
		# What was sent belongs to the link's thread, where `lost` walks it
		if loop := self.link.loop:
			loop.call_soon_threadsafe(self.link.copier.sent.pop, conversation.id, None)

		folder, copy = self.link.mirror.files(conversation.id), self.link.mirror.transcript(conversation.id)
		if not folder or not copy or self.link.mirror.meta(conversation.id).get("cut"):
			return
		projects = live.account.projects if live else PROJECTS
		if (own := transcripts.sessions(copy.stem, projects)) and own[0].stat().st_size >= copy.stat().st_size:
			return

		transcripts.place(copy.stem, folder, projects, folder_of(conversation.cwd))
		conversation.session = copy.stem
		self.core.registry.save()
		if live:
			self.core.drop(live)

	def adopt_all(self) -> None:
		""" Tells the hub the conversations the PC holds, each time the connection opens. """
		for conversation in self.core.registry.conversations:
			if conversation.title or conversation.session:
				self.link.send("adopt", conversation=conversation.id, title=conversation.title)
				self.copy(conversation.id)
		for child in self.child_sessions.values():
			self.link.send("child", **child)
		self.tell_matrix()
		self.tell_appearance()
		self.tell_agent_usage()
		self.on_focus()

	def tell_agent_usage(self) -> None:
		""" Sends the hub what each background agent used, which its consumption page shows with the turns of the conversations. """
		self.link.send("agents", agents=usage_log.for_hub())

	def tell_appearance(self) -> None:
		""" Sends the hub her name and the face of her skin, which the phones show in place of Claire's. """
		self.link.send("appearance", **self.core.appearance())

	def tell_matrix(self) -> None:
		""" Sends the hub the whole tool matrix, which the PC owns: the hub shows it, and while the PC is away, its copy. """
		self.link.send("matrix", **self.core.matrix_tree())

	def on_focus(self) -> None:
		""" Tells the hub which conversation the PC's voice talks to, after telling it of that conversation,
		none while it is blank: the hub learns of it with its first prompt. """
		conversation = self.core.registry.current()
		self.voice = "" if conversation.blank else conversation.id
		if self.voice:
			self.link.send("adopt", conversation=conversation.id, title=conversation.title)
		self.link.send("focus", conversation=self.voice)

	def on_child(self, child: JsonDict) -> None:
		""" Tells the hub what a child session her face follows has done since the last time: its `id`, `name`, `state`,
		`session`, `cwd` and the `events` that follow the `start` first ones. All of them are kept, told again once reconnected. """
		conversation_id = CHILD_PREFIX + str(child["id"])
		start, events = int(child.get("start") or 0), list(child.get("events") or [])
		message: JsonDict = {
			"conversation": conversation_id, "title": child["name"], "state": child["state"],
			"session": child.get("session") or "", "cwd": child.get("cwd") or "", "start": start, "events": events,
		}
		known: list[JsonDict] = self.child_sessions.get(conversation_id, {}).get("events", [])
		self.child_sessions[conversation_id] = {**message, "start": 0, "events": known[:start] + events}
		self.link.send("child", **message)
		if child["state"] != "running":
			self.copy(conversation_id)

	def on_child_refused(self, child: JsonDict) -> None:
		self.link.tell(CHILD_PREFIX + str(child["id"]), "failed", text=str(child["text"]))

	def on_renamed(self, conversation: Conversation) -> None:
		self.link.send("adopt", conversation=conversation.id, title=conversation.title)

	def on_hook(self, conversation: Conversation, event: JsonDict) -> bool:
		""" Tells the hub a turn's prompt, tool calls and reply, the prompt only when it came another way than the hub.
		Says whether the turn that ends came from the hub, which her face then does not announce on the PC. """
		if event["hook_event_name"] in ("PreToolUse", "Stop", "StopFailure") or compacted_by_hand(event):
			self.release(conversation)
		match event["hook_event_name"]:
			case "UserPromptSubmit":
				if took_sent(self.from_hub.get(conversation.id, []), event["prompt"]):
					self.remote.add(conversation.id)
					return False
				self.remote.discard(conversation.id)
				self.link.send("adopt", conversation=conversation.id, title=conversation.title)
				if conversation.id == self.core.registry.focused != self.voice:
					self.voice = conversation.id
					self.link.send("focus", conversation=conversation.id)
				origin = self.origin_of(conversation, event["prompt"])
				heard = self.core.listener.corrector.heard_as(event["prompt"])
				extra = {name: value for name, value in (("origin", origin), ("heard", heard)) if value}
				self.link.tell(conversation.id, "prompt", text=event["prompt"], **extra)
			case "PreToolUse":
				use = str(event.get("tool_use_id") or "")
				self.link.tell(conversation.id, "tool", tool=event["tool_name"], input=shortened(event["tool_input"]), use=use)
			case "PostToolUse" | "PostToolUseFailure" if result := hooks.result_of(event):
				self.link.tell(conversation.id, "result", **outcome_of(result))
			case "MessageDisplay":
				self.tell_said(conversation, event)
			case "Stop":
				self.on_stop(conversation, event)
				return conversation.id in self.remote
			case "StopFailure":
				self.link.tell(conversation.id, "failed", text=event["error"])
				return conversation.id in self.remote
			# A /compact asked for is no turn of the model: no hook but this one ends it
			case "PostCompact" if compacted_by_hand(event):
				sent = self.from_hub.get(conversation.id, [])
				self.from_hub[conversation.id] = [text for text in sent if not text.startswith("/compact")]
				self.link.tell(conversation.id, "reply", text=COMPACTED)
			case _:
				pass
		return False

	def tell_said(self, conversation: Conversation, event: JsonDict) -> None:
		""" Tells the hub a text she wrote between two tool calls, once its last piece came. """
		text = self.saying.pop(event["message_id"], "") + event["delta"]
		if not event["final"]:
			self.saying[event["message_id"]] = text
		elif text.strip():
			self.link.tell(conversation.id, "said", text=text.strip())

	def on_stop(self, conversation: Conversation, event: JsonDict) -> None:
		""" Tells the hub a turn's reply, where it ended and what it used, and has the conversation's copy brought up to date. """
		session = self.core.session_of(conversation)
		if session.terminal:
			ended = (session, Path(event["cwd"]), Path(event["transcript_path"]))
			threading.Thread(target=self.tell_terminal_turn, args=ended, daemon=True, name="turn").start()
		else:
			level = session.choice.effort or effort(session.account.config)
			told = (conversation.id, Path(event["cwd"]), session.model, level)
			threading.Thread(target=self.tell_place, args=told, daemon=True, name="place").start()
		self.link.tell(conversation.id, "reply", text=event["last_assistant_message"] or "")
		self.measure(conversation.id)
		if transcript := event.get("transcript_path"):
			self.link.copy_later(conversation.id, Path(transcript), str(event.get("cwd") or ""))

	def expect(self, conversation: Conversation, text: str, origin: str) -> None:
		""" Keeps who wrote a prompt the app sends the conversation, such as `child` for a child session's report,
		which the hub then shows apart from the user's prompts. """
		self.written.setdefault(conversation.id, []).append((text, origin))

	def origin_of(self, conversation: Conversation, prompt: str) -> str:
		""" Who wrote a prompt that starts a turn, when the app did, forgotten from then on: empty for the user. """
		written = self.written.get(conversation.id, [])
		if not (found := next((item for item in written if prompt.startswith(item[0])), None)):
			return ""
		written.remove(found)
		return found[1]

	def tell_place(self, conversation_id: str, folder: Path, model: str, level: str) -> None:
		""" Tells the hub where a turn ended, on a thread of its own, as git may take seconds to name the branch. """
		self.link.tell(conversation_id, "place", **place_of(folder, branch_of(folder), model, level))

	def tell_terminal_turn(self, session: Session, folder: Path, transcript: Path) -> None:
		""" Tells the hub what a turn of the remote control mode used, read from its transcript once Claude Code wrote its end
		there, where it ended, and every `LIMITS_EVERY_S` the plan's limits from `/usage`: what a headless session tells
		on its own lines. """
		deadline = time.monotonic() + TRANSCRIPT_WAIT_S
		while True:
			spent, session.context, model = stream.spent_in_transcript(transcripts.last_turn(transcript))
			if spent.duration_ms or time.monotonic() > deadline:
				break
			time.sleep(TRANSCRIPT_POLL_S)
		session.model = model or session.model
		self.on_spent(session, spent)
		level = session.choice.effort or effort(session.account.config)
		self.tell_place(session.conversation.id, folder, session.model, level)

		# `/usage` reads the account Claude Code signs in with by default
		account = session.account
		if account.config or time.monotonic() - self.limits_read.get(account.name, -math.inf) < LIMITS_EVERY_S:
			return
		self.limits_read[account.name] = time.monotonic()
		if usage := panels.plan_usage(PROBE_FLAGS):
			used = {"five_hour": usage.window.percent / 100, "seven_day": usage.week.percent / 100}
			self.on_limited(session.conversation, account.name, used, max(used.values()) < 1)

	def hold(self, conversation: Conversation, text: str) -> None:
		""" Keeps a prompt said during a turn until the turn's next step, and shows it on the hub, which may cancel it until then. """
		self.numbers += 1
		self.held.setdefault(conversation.id, []).append((self.numbers, text))
		self.link.send("adopt", conversation=conversation.id, title=conversation.title)
		self.link.tell(conversation.id, "waiting", text=text, key=self.numbers)

	def release(self, conversation: Conversation) -> None:
		""" Sends the session the prompts held for it, which Claude Code takes at its next step. """
		for _number, text in self.held.pop(conversation.id, []):
			self.core.session_of(conversation).send(text)

	def on_stopped(self, conversation: Conversation) -> None:
		self.held.pop(conversation.id, None)
		self.written.pop(conversation.id, None)
		self.link.tell(conversation.id, "failed", text=STOPPED)

	def on_session(self, conversation: Conversation) -> None:
		self.link.tell(conversation.id, "session", session=conversation.session, account=conversation.account)

	def on_asked(self, conversation: Conversation, request: str, tool: str, tool_input: JsonDict) -> None:
		self.link.tell(conversation.id, "asked", **asked_of(request, tool, tool_input))

	def on_limited(self, conversation: Conversation, account: str, used: dict[str, float], allowed: bool) -> None:
		self.link.tell(conversation.id, "limits", used=used, allowed=allowed, account=account)

	def on_spent(self, session: Session, spent: stream.Spent) -> None:
		usage = usage_of(spent, session.context, session.model, session.account.name)
		self.link.tell(session.conversation.id, "usage", **usage)

	def on_lost(self, conversation: Conversation) -> None:
		""" Ends on the hub a turn whose session stopped before it did, with the prompts held for it. """
		self.held.pop(conversation.id, None)
		self.from_hub.pop(conversation.id, None)
		self.written.pop(conversation.id, None)
		self.link.tell(conversation.id, "died")


# Functions
def took_sent(sent: list[str], prompt: str) -> bool:
	""" Whether the prompt that starts a turn is one of those the hub sent, then forgotten: the longest of them it starts with,
	as the remote control mode types a prompt's pictures after it. A picture sent alone has an empty text, which still counts.

	>>> sent = ["", "Et ça ?"]
	>>> took_sent(sent, "Et ça ? (pictures: C:/captures/pasted-1.png)"), sent
	(True, [''])
	>>> took_sent(sent, ""), sent
	(True, [])
	>>> took_sent(sent, "Lance les tests.")
	False
	"""
	if (found := max((text for text in sent if prompt.startswith(text)), key=len, default=None)) is None:
		return False
	sent.remove(found)
	return True


def compacted_by_hand(event: JsonDict) -> bool:
	""" Whether the hook ends a `/compact` that was asked for, unlike the one Claude Code runs by itself within a turn.

	>>> compacted_by_hand({"hook_event_name": "PostCompact", "trigger": "manual"})
	True
	>>> compacted_by_hand({"hook_event_name": "PostCompact", "trigger": "auto"})
	False
	"""
	return event["hook_event_name"] == "PostCompact" and event["trigger"] != "auto"


def resumes(session: Session) -> bool:
	""" Whether the session resumes its conversation, as `Session.resume` decides, so that it needs no history of it. """
	conversation = session.conversation
	return bool(conversation.session or transcripts.sessions(conversation.id, session.account.projects))

