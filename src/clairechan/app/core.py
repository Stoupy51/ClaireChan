""" ClaireChan's core: her Claude Code conversations, her ears and her voice, in the process that lasts as long as the app runs.

Her face (`clairechan.face`: her windows, her reactions and her actions) is a process of its own, which the core starts,
talks to over a local socket, and starts again alone to apply a change to its code.
"""
# Imports
import base64
import faulthandler
import json
import logging
import os
import re
import signal
import subprocess
import sys
import threading
import time
import webbrowser
from datetime import datetime
from functools import partial
from logging.handlers import RotatingFileHandler
from pathlib import Path

import stouputils as stp
from PySide6.QtCore import QCoreApplication, QFileSystemWatcher, QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from stouputils.typing import JsonDict

from clairechan import i18n, launcher, matrix, modules, parts, updater
from clairechan.changes import Changes, in_repository, reach_this_process
from clairechan.claude_code import mcp_servers, probes, stream, transcripts
from clairechan.config import USER_CONFIG, Config
from clairechan.console import enable_colors
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.copies import Rules
from clairechan.conversations.permission import answered
from clairechan.conversations.registry import Conversation, Registry, full_listing, name, pick, title_of
from clairechan.hub import service
from clairechan.hub_link import HubBridge, HubLink
from clairechan.hub_protocol.settings import HubSettings
from clairechan.i18n import tr
from clairechan.launcher import CHANGED, READY, RESTART, SET_ASIDE
from clairechan.link import PEER
from clairechan.mcp import ActionServer
from clairechan.modules import skins
from clairechan.paths import APP_DATA, CRASH_FILE, LOG_FILE, ROOT
from clairechan.runner import wsl
from clairechan.runner.client import read_token
from clairechan.services import claude
from clairechan.session import DENIED, HookServer, Session, StreamSession, forget_files
from clairechan.voice import mixer, push_to_talk
from clairechan.voice.audio import GPU, microphone
from clairechan.voice.correction import Corrector
from clairechan.voice.engines.base import Vowels
from clairechan.voice.listener import Listener
from clairechan.voice.meeting import MEETING
from clairechan.voice.speech import Voice

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
""" The app's own log, kept at INFO while the libraries stay at WARNING. """
LOG_BYTES: int = 5_000_000
LOG_BACKUPS: int = 20
""" The log is cut every `LOG_BYTES`, and these many older files are kept besides the current one (about 100 MB, weeks of use). """
CRASH_MARKER: str = "=== start "
""" Written to the crash file at each start, so that what follows the last one is what the last run left. """
STARTUP_S: float = 60.0
""" How long the session, Whisper and her face may take to start before the app reports them as failed. """
FACE_START_S: float = 20.0
""" How long her face may take to say hello before the change it starts on is put aside, or it is started once more. """
FACE_SETTLED_S: float = 60.0
""" A face that ran this long before stopping by itself is not counted with the ones that stopped before it. """
ASK_FIRST_S: float = 4.0
""" How long a tool call waits for her face to say whether the user must be asked first, within the 5 s its hook has. """
SESSION_RETRY_S: float = 60.0
""" A Claude Code that stops sooner than this after it started is not started again, as it would stop again. """
TIDY_MS: int = 5 * 60_000
""" How often the sessions of conversations left aside are checked, to close the idle ones. """
IDLE_CLOSE_S: float = 30 * 60.0
""" How long the session of a conversation her voice does not talk to may run nothing before it is closed. """
CLAUDE_ONLY: tuple[str, ...] = ("claude",)
""" The engines of her own sessions, whose hooks and tools are Claude Code's: a Codex account is for the runners. """
CONTINUE: str = "Continue."
""" What a conversation is told once it goes on with another account, after its turn failed on the limits of the first. """
COMPACT_TIMEOUT_MS: int = 180_000
""" How long quitting waits for the session's compaction. """
RESTART_DELAY_MS: int = 2500
""" How long she keeps to say she restarts before the app quits. """
FULL_RESTART: str = '{"files": [], "since": ""}'
""" The change line of a restart that applies no change to the code, so the launcher puts nothing aside. """
INSTANCE_NAME: str = "ClaireChan"
""" Local server of the running app: a new one connects to it to have it quit. """
PIPES: str = "\\\\.\\pipe\\"
""" Where Windows lists the named pipes, the local server among them, without connecting to them. """
SAVED_MS: int = 300
""" Quiet time after the config file changed before it is read, as editors write it in several steps. """
CLAUDE_CODE_WEB: str = "https://claude.ai/code"
""" Where a click on her goes while her session has no Remote Control link yet. """


# Classes
class Face(QObject):
	""" Her face, a process started again when it stops by itself or to apply a change to its code. """
	stopped = Signal(object)
	""" The process that ended, told by the thread that read its log. """
	gave_up = Signal()
	""" Her face keeps stopping, on code that is not a change to put aside. """

	def __init__(self) -> None:
		super().__init__()
		self.changes = Changes()
		self.edited: list[str] = []
		""" The files of the change her starting face applies, put aside if it does not start. """
		self.aside = os.environ.get(SET_ASIDE, "")
		""" The files of a change that broke the app and was put aside, which she tells the user once. """
		self.stops = 0
		self.closing = False
		self.ready = threading.Event()
		""" Set once a face has said hello. """
		self.server = QLocalServer(self)
		self.server.listen(f"{INSTANCE_NAME}-{os.getpid()}")
		self.server.newConnection.connect(lambda: PEER.attach(self.server.nextPendingConnection()))
		self.late = QTimer(self, singleShot=True, interval=round(1000 * FACE_START_S))
		self.late.timeout.connect(self.on_failed)
		self.stopped.connect(self.on_stopped)
		self.start()

	def start(self) -> None:
		self.started_at = time.monotonic()
		self.process = subprocess.Popen(
			[launcher.role_python("Face"), "-m", "clairechan.face", self.server.serverName()],
			stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
			text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
		)
		threading.Thread(target=self.relay_log, args=(self.process,), daemon=True).start()
		self.late.start()

	def relay_log(self, process: subprocess.Popen[str]) -> None:
		""" Writes what the face logs, and the errors it prints, in the app's log until it ends. """
		assert process.stderr
		for line in process.stderr:
			LOG.info("Face: %s", line.rstrip())
		self.stopped.emit(process)

	def apply_changes(self) -> None:
		""" Starts again what runs the code the session changed, if it did: her face alone, or the whole app. """
		edited = self.changes.edited()
		if not edited:
			return
		if reach_this_process(edited) or service.reached(edited):
			LOG.info("Restarting the app for: %s", ", ".join(edited))
			restart(json.dumps({"files": in_repository(edited), "since": self.changes.since}))
			return

		LOG.info("Restarting her face for: %s", ", ".join(edited))
		self.edited = in_repository(edited)
		self.replace()

	def replace(self) -> None:
		old = self.process
		self.start()
		old.kill()

	def on_hello(self) -> None:
		LOG.info("Her face is there, %.1f s after it started", time.monotonic() - self.started_at)
		self.late.stop()
		self.ready.set()
		self.changes.applied()
		self.edited = []
		if self.aside:
			PEER.send("set_aside", reason=self.aside)
			self.aside = ""

	def on_stopped(self, process: subprocess.Popen[str]) -> None:
		if process is self.process and not self.closing:
			self.on_failed()

	def on_failed(self) -> None:
		""" Her face stopped by itself or did not say hello in time: its change is put aside, or it starts again a few times. """
		if self.edited:
			LOG.error("Her face does not start on this change, put aside: %s", ", ".join(self.edited))
			launcher.set_aside(self.edited, self.changes.since)
			self.aside = ", ".join(Path(file).name for file in self.edited)
			self.edited = []
		else:
			self.stops = self.stops + 1 if time.monotonic() - self.started_at < FACE_SETTLED_S else 1
			LOG.error("Her face stopped by itself, %s time in a row", self.stops)
			if self.stops >= launcher.MAX_CRASHES:
				self.gave_up.emit()
				return
		self.replace()

	def close(self) -> None:
		self.closing = True
		self.process.kill()


@stp.inheritable
class Core(QObject):
	""" Carries out what her face asks of her conversations, her ears and her voice. """

	def __init__(
		self, face: Face, hooks: HookServer, tools: ActionServer, listener: Listener, voice: Voice, hub: HubLink | None = None,
		engine: type[Session] = StreamSession,
	) -> None:
		super().__init__()
		self.face, self.hooks, self.tools, self.listener, self.voice = face, hooks, tools, listener, voice
		self.engine = engine
		""" What runs her conversations: headless sessions, or the single one of the remote control mode. """
		self.registry = Registry()
		self.pool = Pool.load()
		self.sessions: dict[str, Session] = {}
		""" The conversations whose Claude Code runs, by their id. The others start again on their next prompt. """
		self.permissions: dict[int, tuple[Session, str, JsonDict]] = {}
		""" The permission requests waiting for the user's answer, by the number her face was given. """
		self.asked_count = 0
		""" How many permission requests her face was given, the number of the last one: a number is never given twice,
		so that a late answer never reaches a newer request. """
		self.changes_waiting = False
		""" Her face was free while another conversation ran a turn: the code changed is reloaded once that turn ends. """
		self.groups: list[matrix.Group] = []
		""" The groups of her actions, as her face loaded them, which place the servers in the tool matrix. """
		self.group_tools: dict[str, list[str]] = {}
		""" The names of the actions of each group, by its id. """
		self.servers = mcp_servers.merged(mcp_servers.remembered(), {server: [] for server in mcp_servers.configured()})
		""" The MCP servers of the user the sessions load beside hers, with their tools, as far as they are known. """
		try:
			self.matrix = matrix.load()
		except ValueError:
			self.matrix = matrix.Matrix()
		self.deny()
		self.hub = parts.part("hub_bridge", HubBridge)(hub, self) if hub else None
		""" The PC as the hub's runner, when it was paired: the phone's conversations run here, and every conversation shows there. """
		if self.hub:
			self.hub.settled.connect(tell_settled)
		PEER.received.connect(self.on_message)
		hooks.posted.connect(self.on_hook)
		self.tidy = QTimer(self, interval=TIDY_MS)
		self.tidy.timeout.connect(self.close_idle)
		self.tidy.start()
		self.updating = threading.Thread()
		self.follower = QTimer(self, interval=1000 * updater.CHECK_S)
		self.follower.timeout.connect(self.follow_branch)
		self.follower.start()
		self.focused()

	def follow_branch(self) -> None:
		""" Pulls the followed branch in a thread, as git may take seconds: `apply_changes` reloads the changed files. """
		if (branch := self.listener.config.update_branch) and not self.updating.is_alive():
			verify = {"verify": self.listener.config.update_verify_signatures}
			self.updating = threading.Thread(target=updater.update, args=(ROOT, branch), kwargs=verify, daemon=True)
			self.updating.start()

	def apply_when_free(self) -> None:
		""" Reloads the code changed once no conversation runs a turn, as restarting the core would cut the turn of another
		conversation than the one her face shows. """
		self.changes_waiting = any(session.occupied for session in self.sessions.values())
		if not self.changes_waiting:
			self.face.apply_changes()

	def on_message(self, kind: str, fields: JsonDict) -> None:
		match kind:
			case "hello":
				self.take_tools(fields)
				welcome = {"tools_url": self.tools.urls["child"], "terminal": self.engine.terminal, "phone": self.hub is not None}
				PEER.send("welcome", **welcome)
				self.face.on_hello()
				self.tell_problems()
			case "tools":
				self.take_tools(fields, live=True)
			case "type":
				self.type(fields["text"], fields["origin"])
			case "restart_session":
				self.restart_sessions()
			case "interrupt":
				if session := self.sessions.get(self.registry.focused):
					session.stop()
			case "open_session":
				webbrowser.open(self.focused().link or CLAUDE_CODE_WEB)
			case "compact":
				if session := self.sessions.get(self.registry.focused):
					session.compact()
			case "conversation":
				PEER.reply(fields["ask"], text=self.on_conversation(fields["op"], fields.get("value") or ""))
			case "say":
				self.voice.say(fields["text"], fields["style"])
			case "hush":
				self.voice.hush()
			case "volume":
				self.voice.volume = fields["value"]
			case "asking":
				self.listener.asking = fields["on"]
				self.listener.questions = fields.get("questions", False)
			case "cancel":
				self.listener.cancel()
			case "verdict":
				self.on_verdict(fields["request"], fields["allowed"], fields.get("answers"))
			case "meeting":
				PEER.reply(fields["ask"], text=start_meeting() if fields["on"] else MEETING.stop())
			case "child":
				if self.hub:
					self.hub.on_child(fields)
			case "child_refused":
				if self.hub:
					self.hub.on_child_refused(fields)
			case "agents_logged":
				if self.hub:
					self.hub.tell_agent_usage()
			case "free":
				self.apply_when_free()
			case "quit":
				shut_down(self)
			case "restart_app":
				QTimer.singleShot(RESTART_DELAY_MS, partial(restart, FULL_RESTART))
			case _:
				LOG.warning("Unknown message from her face: %s", kind)

	def take_tools(self, fields: JsonDict, *, live: bool = False) -> None:
		""" Gives the sessions the tools her face offers, her ears the phrases of her actions, and the sessions the rules that deny
		the MCP servers and tools the matrix switched off, as the tool matrix leaves them.

		A session that holds no stream to be told, or whose rules changed, which it reads only as it starts, is started again:
		at once as her face starts, and once she has nothing running when the user switched the matrix (`live`).
		"""
		self.listener.phrases = {name: re.compile(phrase, re.IGNORECASE) for name, phrase in fields["phrases"].items()}
		self.matrix = matrix.from_json(fields["matrix"])
		self.groups = [matrix.group_from_json(group) for group in fields["groups"]]
		self.group_tools = {str(group["id"]): list(group.get("tools") or []) for group in fields["groups"]}
		rules_changed = self.deny()
		self.tell_servers()
		unheard = "main" in self.tools.offer(fields["tools"])
		if not (unheard or rules_changed):
			return
		if live:
			PEER.send("restart_wanted")
		else:
			self.restart_sessions()

	def deny(self) -> bool:
		""" Sets the rules that deny the sessions the servers and tools the matrix switched off, and says whether they changed. """
		rules = self.matrix.deny_rules(self.matrix.layout(self.groups, self.servers), self.servers)
		changed = rules != DENIED
		DENIED[:] = rules
		return changed

	def tell_servers(self) -> None:
		""" Tells her face the servers known and the rules that deny them, for her menu and the sister sessions she starts,
		and the hub the whole matrix. """
		PEER.send("servers", servers=self.servers, denied=list(DENIED))
		if self.hub:
			self.hub.tell_matrix()

	def appearance(self) -> JsonDict:
		""" Her name and the face of her skin as the phones show them, its round icon, and the glossary the hub's ears hear with. """
		config = self.listener.config
		worn = skins.load(config.skin)
		face = f"data:image/png;base64,{base64.b64encode(skins.face_png(worn)).decode()}"
		icon = f"data:image/x-icon;base64,{base64.b64encode(skins.icon(worn)).decode()}"
		heard = {"glossary": config.glossary, "correct": config.correct_messages}
		return {"name": config.name, "skin": worn.id, "face": face, "icon": icon, **heard}

	def matrix_tree(self) -> JsonDict:
		""" The tool matrix as the hub shows it. """
		return matrix.tree(self.matrix, self.matrix.layout(self.groups, self.servers), self.group_tools | self.servers)

	def set_switch(self, path: str, on: bool) -> None:
		""" Sets a switch of the matrix for the hub: written to `tools.toml`, which her face applies, the hub then told back. """
		try:
			current = matrix.load()
		except ValueError as error:
			LOG.warning("The hub's switch %s is not applied: %s", path, error)
			return
		matrix.save(current.switched(path, on))

	def on_loaded(self, _session: Session, started: stream.Started) -> None:
		""" A session started: the servers it loaded join those known, and a tool it kept against the rules is logged. """
		if kept := [tool for tool in started.tools if mcp_servers.denied(tool, DENIED)]:
			LOG.warning("Claude Code kept tools the tool matrix denies: %s", ", ".join(kept))
		seen = mcp_servers.tools_by_server([server for server, _status in started.servers], started.tools)
		if (known := mcp_servers.merged(self.servers, seen)) == self.servers:
			return
		self.servers = known
		mcp_servers.remember(known)
		if self.deny():
			PEER.send("restart_wanted")
		self.tell_servers()

	def session_of(self, conversation: Conversation) -> Session:
		""" The conversation's Claude Code, started on the account the pool chooses when it does not run. """
		if live := self.sessions.get(conversation.id):
			return live
		account = self.pool.choose(conversation.account, engines=CLAUDE_ONLY)
		if account.name != conversation.account:
			self.move(conversation, account)
		session = self.engine(conversation, account, self.hooks.url, self.tools.urls["main"], self.listener.config)
		session.asked.connect(self.on_asked)
		session.expired.connect(self.on_expired)
		session.limited.connect(self.on_limited)
		session.died.connect(self.on_session_died)
		session.stopped.connect(self.on_stopped)
		session.spent.connect(self.on_spent)
		session.measured.connect(self.on_measured)
		session.stuck.connect(self.on_stuck)
		session.loaded.connect(self.on_loaded)
		self.sessions[conversation.id] = session
		return session

	def focused(self) -> Session:
		return self.session_of(self.registry.current())

	def move(self, conversation: Conversation, account: Account) -> None:
		""" Has the conversation go on with another account, its transcript copied to that account's folder. """
		LOG.info("Conversation %s moves from the account %s to %s", conversation.id[:8], conversation.account, account.name)
		if conversation.session:
			transcripts.carry(conversation.session, self.pool.find(conversation.account).projects, account.projects)
		conversation.account = account.name
		self.registry.save()

	def type(self, text: str, origin: str = "") -> None:
		""" Sends a prompt to the conversation her voice talks to, which takes its title from its first one the user said.
		`origin` names who wrote it when the app did, which the hub shows apart from the user's prompts. """
		conversation = self.registry.current()
		if not conversation.title and not origin and not text.startswith("/"):
			conversation.title = title_of(text)
		self.registry.touch(conversation)

		if self.hub:
			self.hub.take_back(conversation)
		if origin and self.hub:
			self.hub.expect(conversation, text, origin)
		session = self.focused()
		if session.busy and self.hub:
			self.hub.hold(conversation, text)
		else:
			session.send(text)

	def on_conversation(self, op: str, value: str) -> str:
		""" Lists, starts, picks or renames a conversation, and returns what she says about it. """
		match op:
			case "new":
				conversation = self.registry.add(value)
				self.refocus()
				return tr(f"New conversation: {name(conversation)}.", f"Nouvelle conversation : {name(conversation)}.")
			case "switch":
				return self.switch(value)
			case "rename":
				self.registry.current().title = value.strip(" .!?")
				self.registry.save()
				if self.hub:
					self.hub.on_renamed(self.registry.current())
				return tr(f"Renamed: {value}.", f"Renommée : {value}.")
			case _:
				return self.listing()

	def listing(self) -> str:
		""" Her conversations, and those of the hub when the PC is its runner. """
		return full_listing(self.registry, [str(entry.get("title") or "") for entry in self.hub.others()] if self.hub else [])

	def find(self, spoken_name: str) -> Conversation | None:
		""" The conversation a spoken name means, hers or one of the hub's, which becomes hers. """
		if (conversation := self.registry.find(spoken_name)) or not self.hub:
			return conversation
		others = self.hub.others()
		index = pick(spoken_name, [str(entry.get("title") or "") for entry in others], offset=len(self.registry.conversations))
		return None if index is None else self.hub.take(others[index])

	def switch(self, spoken_name: str) -> str:
		if not (conversation := self.find(spoken_name)):
			return tr(
				f"I don't find the conversation {spoken_name}. Here they are:\n{self.listing()}",
				f"Je ne trouve pas la conversation {spoken_name}. Les voici :\n{self.listing()}",
			)
		self.registry.focus(conversation)
		self.refocus()
		return tr(f"Back to {name(conversation)}.", f"On reprend {name(conversation)}.")

	def refocus(self) -> None:
		""" Tells her face whether the conversation her voice now talks to runs a turn, starting its Claude Code if need be,
		and the hub which one it is. """
		PEER.send("focus", busy=self.focused().busy)
		if self.hub:
			self.hub.on_focus()

	def on_hook(self, conversation_id: str, event: JsonDict) -> None:
		""" Follows a session's hook event, which her face reacts to for the conversation her voice talks to. """
		if not (session := self.sessions.get(conversation_id)):
			return
		session.on_hook(event)
		conversation = session.conversation
		if event["session_id"] != conversation.session:
			conversation.session = event["session_id"]
			self.registry.save()
			if self.hub:
				self.hub.on_session(conversation)

		hook = event["hook_event_name"]
		remote = self.hub.on_hook(conversation, event) if self.hub else False
		if conversation_id == self.registry.focused:
			self.on_focused_hook(event)
		elif hook in ("Stop", "StopFailure") and not remote:
			reply = event["last_assistant_message"] if hook == "Stop" else event["error"]
			PEER.send("background", title=name(conversation), reply=reply or "", failed=hook == "StopFailure")

		if hook == "StopFailure" and event["error"] == "rate_limit":
			self.on_rate_limit(session)
		elif hook in ("Stop", "StopFailure") and self.changes_waiting and conversation_id != self.registry.focused:
			self.apply_when_free()

	def on_focused_hook(self, event: JsonDict) -> None:
		""" Her face reacts to a hook event of the conversation her voice talks to, whose replies her ears keep for the
		corrections of the next requests. """
		PEER.send("hook", event=event)
		if event["hook_event_name"] == "Stop":
			self.listener.corrector.remember(self.listener.config.name, event["last_assistant_message"] or "")

	def on_asked(self, session: Session, request: str, tool: str, tool_input: JsonDict) -> None:
		self.asked_count += 1
		number = self.asked_count
		self.permissions[number] = (session, request, tool_input)
		title = "" if session.conversation.id == self.registry.focused else name(session.conversation)
		PEER.send("permission", request=number, tool=tool, input=tool_input, title=title)
		if self.hub:
			self.hub.on_asked(session.conversation, request, tool, tool_input)

	def on_verdict(self, number: int, allowed: bool | None, answers: JsonDict | None = None) -> None:
		""" Gives the session that waits the user's answer: True, False, or None when they gave none, with the `answers`
		picked on the phone for a question. With the hub, a request her voice got no answer to waits for the phone instead,
		which answers it or not. """
		if allowed is None and self.hub and number in self.permissions:
			LOG.info("Permission %s unanswered by voice, left to the phone", number)
			return
		if pending := self.permissions.pop(number, None):
			session, request, tool_input = pending
			session.answer(request, answered(tool_input, answers) if answers else tool_input, allowed)

	def on_expired(self, session: Session, request: str) -> None:
		""" Has her face stop asking a permission request that its session left to Claude Code's dialog, unanswered by voice. """
		for number, (asking, asked, _tool_input) in list(self.permissions.items()):
			if asking is session and asked == request:
				del self.permissions[number]
				PEER.send("permission_expired", request=number, open=True)

	def on_limited(self, session: Session, used: dict[str, float], allowed: bool) -> None:
		self.pool.update(session.account.name, used, allowed=allowed)
		if self.hub:
			self.hub.on_limited(session.conversation, session.account.name, used, allowed)

	def on_rate_limit(self, session: Session) -> None:
		""" The account hit its limits: the conversation goes on with another account that has room, if there is one.
		The remote control mode keeps each session on its account. """
		if self.engine.terminal:
			return
		self.pool.exhaust(session.account.name)
		account = self.pool.choose(session.account.name, engines=CLAUDE_ONLY)
		if account == session.account:
			return
		conversation = session.conversation
		self.drop(session)
		self.session_of(conversation).send(CONTINUE)
		PEER.send("account_switched", account=account.name)

	def on_stopped(self, session: Session) -> None:
		""" Ends the stopped turn on the hub and, for the conversation her voice talks to, on her face. """
		if self.hub:
			self.hub.on_stopped(session.conversation)
		if session.conversation.id == self.registry.focused:
			PEER.send("stopped")

	def on_stuck(self, session: Session, screen: str) -> None:
		""" Shows on her face what holds the hidden screen of the conversation her voice talks to. """
		if session.conversation.id == self.registry.focused:
			PEER.send("session_stuck", screen=screen)

	def on_spent(self, session: Session, spent: stream.Spent) -> None:
		if self.hub:
			self.hub.on_spent(session, spent)

	def on_measured(self, session: Session, breakdown: JsonDict) -> None:
		if self.hub:
			self.hub.link.tell(session.conversation.id, "context", **breakdown)

	def lost(self, session: Session) -> None:
		""" Tells the hub the turn of a session that stops is lost, so that its conversation does not wait for it forever. """
		if self.hub and session.occupied:
			self.hub.on_lost(session.conversation)

	def on_session_died(self, session: Session) -> None:
		conversation = session.conversation
		if self.sessions.get(conversation.id) is not session:
			return
		self.lost(session)
		del self.sessions[conversation.id]
		self.forget_permissions(session)
		if conversation.id != self.registry.focused:
			LOG.warning("Claude Code of the conversation %s stopped by itself", conversation.id[:8])
			return
		if time.monotonic() - session.started_at < SESSION_RETRY_S:
			LOG.error("Claude Code stopped right after it started: it is not started again before the next prompt")
			return
		LOG.warning("Claude Code stopped by itself: starting it again on the same conversation")
		self.focused()
		PEER.send("session_lost")

	def listen_to(self, conversation: Conversation) -> None:
		""" Has her voice talk to a conversation, as asked from the phone. """
		self.registry.focus(conversation)
		self.refocus()

	def detach(self) -> None:
		""" Has her voice talk to no conversation of the hub, as asked from another device: her next request starts a new one. """
		self.registry.detach()
		self.refocus()

	def forget(self, conversation_id: str) -> None:
		""" Closes and forgets a conversation deleted on another device, her voice going to another one if it talked to it. """
		if session := self.sessions.get(conversation_id):
			self.drop(session)
		if self.registry.remove(conversation_id):
			self.refocus()

	def drop(self, session: Session) -> None:
		""" Closes a session, whose conversation starts again on its next prompt. """
		session.close()
		del self.sessions[session.conversation.id]
		self.forget_permissions(session)

	def forget_permissions(self, session: Session) -> None:
		""" Has her face stop asking the permission requests of a session that has ended, whose answer reaches nobody. """
		for number, (asking, _request, _tool_input) in list(self.permissions.items()):
			if asking is session:
				del self.permissions[number]
				PEER.send("permission_expired", request=number)

	def restart_sessions(self) -> None:
		""" Starts again the session her voice talks to, and closes the others that run nothing. """
		for conversation_id, session in list(self.sessions.items()):
			if conversation_id == self.registry.focused:
				self.lost(session)
				with session.lock:
					session.busy = session.taking = False
				self.forget_permissions(session)
				session.restart(self.listener.config)
			elif not session.occupied:
				self.drop(session)

	def close_idle(self) -> None:
		""" Closes the sessions of the other conversations that ran nothing for `IDLE_CLOSE_S`, as each holds memory. """
		for conversation_id, session in list(self.sessions.items()):
			idle = time.monotonic() - session.active_at > IDLE_CLOSE_S
			if conversation_id != self.registry.focused and not session.occupied and idle:
				self.drop(session)

	def close(self) -> None:
		for session in self.sessions.values():
			session.close()

	def reload_config(self, watcher: QFileSystemWatcher) -> None:
		""" Gives her ears and her voice the saved config. Her face tells the user about it, or that it cannot be read. """
		# Editors save by replacing the file, which drops it from the watch
		watcher.addPath(str(USER_CONFIG))
		try:
			config = Config.load()
		except Exception:
			return
		before, self.listener.config = self.listener.config, config
		self.voice.volume = config.volume
		self.voice.set_engine(config.voice_engine, config.voice_language, config.voice_style)
		self.voice.set_name(config.name)
		mixer.name_session(config.name, skins.icon_file(skins.load(config.skin)))
		self.voice.switch(on=config.speaks, style=config.voice_style)
		told = ("name", "skin", "glossary", "correct_messages")
		if self.hub and any(getattr(config, key) != getattr(before, key) for key in told):
			self.hub.tell_appearance()
		self.tell_problems()

	def tell_problems(self) -> None:
		""" Has her face tell what the core skipped, such as a voice engine that does not exist. """
		if problems := modules.told():
			PEER.send("module_problems", value=problems)


# Functions
def main() -> None:
	""" Starts the app in the background and returns once it reports it is ready, so no console window stays open. """
	enable_colors()
	if INSTANCE_NAME in os.listdir(PIPES):
		stp.progress("ClaireChan is already running: shutting it down first, after it compacts its session when that is large...")
	stp.progress("Starting ClaireChan, which takes about 15 s...")
	# A gui-script would not do: uv makes the venv's pythonw.exe a copy of the console python.exe, which opens a window
	app = subprocess.Popen(
		[launcher.role_python("Launcher"), "-m", "clairechan.launcher"],
		stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
		text=True, creationflags=subprocess.CREATE_NO_WINDOW,
	)
	assert app.stdout
	for line in app.stdout:
		if line == READY:
			stp.info(f'Say "Hey {Config.load().name}, ..." to ask her something, and quit her from her tray icon.')
			return
		print(line, end="", flush=True)
	stp.error(f"ClaireChan stopped while starting, see {stp.CYAN}{LOG_FILE}")


def tell_face(kind: str, value: object = None) -> None:
	""" Tells her face what her ears heard, with its language, which her own lines follow. """
	PEER.send(kind, value=value, language=i18n.heard)


def tell_heard(corrector: Corrector, request: str) -> None:
	""" Tells her face a request her ears heard, with what Whisper wrote of it when Haiku corrected it, empty otherwise. """
	PEER.send("heard", value=request, language=i18n.heard, misheard=corrector.heard_as(request))


def tell_settled(number: int) -> None:
	""" Tells her face that the permission request it asks was answered on another device. """
	PEER.send("settled", request=number)


def tell_speaking(vowels: Vowels) -> None:
	PEER.send("speaking", vowels=vowels)


def start_meeting() -> str:
	""" Starts transcribing the devices the config names, read again so that an edit applies without a restart. """
	try:
		config = Config.load()
	# Whatever the user wrote there: a broken table, a regex that does not compile, a word where a list goes
	except Exception as error:
		return i18n.tr(
			f"I can't read the config to know what to record: {type(error).__name__}: {error}",
			f"Je n'arrive pas à lire la config pour savoir quoi enregistrer : {type(error).__name__} : {error}",
		)
	return MEETING.start(
		microphones=config.meeting_microphones, speakers=config.meeting_speakers, diarization=config.meeting_diarization,
	)


def ask_first(tool: str, tool_input: JsonDict) -> str | None:
	""" Why the session must ask the user before one of her tools acts, which her face knows, None when it need not. """
	if not tool.startswith("mcp__clairechan__"):
		return None
	try:
		return PEER.ask("reason", tool=tool, input=tool_input).result(ASK_FIRST_S)["reason"]
	except (TimeoutError, ConnectionError):
		return tr(
			"Her face does not answer, so nothing says whether this tool is safe to use.",
			"Son visage ne répond pas, rien ne dit si cet outil est sûr.",
		)


def engine(*, remote_control: bool) -> type[Session]:
	""" The engine of her sessions: the remote control mode loads its terminal only when the config chooses it. """
	if not remote_control:
		return parts.part("stream_session", StreamSession)
	from clairechan.remote_control import RemoteSession

	return parts.part("remote_session", RemoteSession)


def report_ready(session: Session, listener: Listener, face: Face) -> None:
	""" Tells `main`, through stdout, how the session and Whisper started, once her face is there. """
	if not face.ready.wait(STARTUP_S):
		return
	if session.started.wait(STARTUP_S):
		stp.info(f"Claude Code runs the conversation: {stp.CYAN}{name(session.conversation)}")
		if session.link:
			stp.info(f"Remote Control: {stp.CYAN}{session.link}")
		stp.info(f"Plan usage: {claude.plan_usage()}")
	else:
		stp.warning("Claude Code did not start: run uv run clairechan-setup, then start the app again", file=sys.stdout)
	if listener.loaded.wait(STARTUP_S):
		stp.info("Whisper runs on the GPU" if GPU else "Whisper runs on the CPU, after the wake phrase only")
	else:
		stp.warning("Whisper did not load", file=sys.stdout)
	stp.info(f"Log: {stp.CYAN}{LOG_FILE}")
	print(READY, end="", flush=True)


def report_update(face: Face) -> None:
	""" Tells her face what broke on a version of Claude Code the probes did not check yet. """
	if not face.ready.wait(STARTUP_S):
		return
	if (update := probes.after_update()) and update.broken:
		PEER.send("claude_code_broke", version=update.version, broken=update.broken)


def restart(change: str) -> None:
	""" Quits for the launcher to start the app again on its changed code. """
	print(CHANGED + change, flush=True)
	QCoreApplication.exit(RESTART)


def shut_down(core: Core) -> None:
	""" Quits, after compacting a large conversation, so that the next start does not reread it all once its prompt cache expired. """
	session = core.sessions.get(core.registry.focused)
	if not session or session.busy or not session.compact():
		PEER.send("quitting", compacting_s=0)
		QCoreApplication.quit()
		return
	PEER.send("quitting", compacting_s=COMPACT_TIMEOUT_MS // 1000)
	session.compacted.connect(QCoreApplication.quit)
	QTimer.singleShot(COMPACT_TIMEOUT_MS, QCoreApplication.quit)


def replace_running_app() -> None:
	""" Has the app already running quit, and waits until it has, so that starting the app again applies new code and settings. """
	running = QLocalSocket()
	running.connectToServer(INSTANCE_NAME)
	if running.waitForConnected(1000):
		running.waitForDisconnected(COMPACT_TIMEOUT_MS + 10_000)


def report_previous_crash() -> None:
	""" Writes in the log what the last run left in the crash file, so that a crash shows next to the lines before it. """
	if not CRASH_FILE.exists():
		return
	_, marker, last_run = CRASH_FILE.read_text(encoding="utf-8").rpartition(CRASH_MARKER)
	if marker and (crash := last_run.partition("\n")[2].strip()):
		LOG.critical("The previous run crashed:\n%s", crash)


def run() -> None:
	APP_DATA.mkdir(parents=True, exist_ok=True)
	logging.basicConfig(
		handlers=[RotatingFileHandler(LOG_FILE, maxBytes=LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")],
		level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s",
	)
	LOG.setLevel(logging.INFO)
	# Without a console the default hooks print tracebacks nowhere
	sys.excepthook = lambda _kind, exception, _trace: logging.critical("Uncaught error", exc_info=exception)
	# A crash in native code, which no Python hook sees, dumps the stack of every thread here
	report_previous_crash()
	crash_log = CRASH_FILE.open("a", encoding="utf-8")
	crash_log.write(f"{CRASH_MARKER}{datetime.now():%Y-%m-%d %H:%M:%S} ===\n")
	crash_log.flush()
	faulthandler.enable(crash_log)
	threading.excepthook = lambda hook: logging.critical("Uncaught error in %s", hook.thread, exc_info=hook.exc_value)
	# Qt's event loop never hands control back to Python's KeyboardInterrupt, so let Ctrl+C end the process directly
	signal.signal(signal.SIGINT, signal.SIG_DFL)

	app = QCoreApplication(sys.argv)
	replace_running_app()
	instance = QLocalServer()
	instance.listen(INSTANCE_NAME)
	config = Config.load()
	mixer.name_session(config.name, skins.icon_file(skins.load(config.skin)))
	parts.ORDER[:] = config.modules
	forget_files()
	face = Face()
	sessions = engine(remote_control=config.remote_control)
	hooks = parts.part("hook_server", HookServer)(ask_first, sessions)
	tools = parts.part("action_server", ActionServer)(PEER)
	listener = parts.part("listener", Listener)(config)
	style = config.voice_style if config.speaks else None
	voice = parts.part("voice", Voice)(
		style, config.volume, listener.wait_for_user, config.voice_engine, config.voice_language, config.name,
	)
	settings = HubSettings.load()
	rules = Rules(settings.own_remotes, settings.never_copied, settings.private_tools)
	hub = parts.part("hub_link", HubLink)(token, settings.runners, rules) if settings.url and (token := read_token()) else None
	core = parts.part("core", Core)(face, hooks, tools, listener, voice, hub, sessions)
	instance.newConnection.connect(partial(shut_down, core))
	face.gave_up.connect(partial(app.exit, 1))
	voice.started.connect(tell_speaking)
	for heard, kind in (
		(listener.woke, "woke"), (listener.dictated, "dictated"), (listener.cancelled, "cancelled"),
		(listener.answered, "answered"), (listener.replied, "replied"), (listener.held, "held"),
		(listener.released, "released"), (listener.unheard, "unheard"), (listener.ears_broken, "ears_broken"),
		(listener.typing, "typing"),
	):
		heard.connect(partial(tell_face, kind))
	listener.heard.connect(partial(tell_heard, listener.corrector))
	for close in (core.close, voice.end, face.close, MEETING.close, listener.corrector.close):
		app.aboutToQuit.connect(close)

	watcher = QFileSystemWatcher([str(USER_CONFIG)])
	saved = QTimer(singleShot=True, interval=SAVED_MS)
	saved.timeout.connect(partial(core.reload_config, watcher))
	watcher.fileChanged.connect(saved.start)
	threading.Thread(target=listener.run, args=(microphone(),), daemon=True).start()
	threading.Thread(
		target=push_to_talk.watch,
		args=(lambda: listener.config.push_to_talk, listener.holding, listener.ctrl_held, listener.press), daemon=True,
	).start()
	# Its waits for the session and Whisper would otherwise freeze the app until they are done
	threading.Thread(target=report_ready, args=(core.focused(), listener, face), daemon=True).start()
	threading.Thread(target=report_update, args=(face,), daemon=True).start()
	if settings.listen:
		service.HubService(app, settings.tls)
	if hub:
		hub.start()
	if hub and settings.wsl:
		runner = wsl.start()
		app.aboutToQuit.connect(partial(wsl.stop, runner))
	code = app.exec()
	LOG.info("Exiting with code %s, threads alive: %s", code, ", ".join(thread.name for thread in threading.enumerate()))
	logging.shutdown()
	# Closing the interpreter while her voice or the microphone uses the audio library corrupts the heap
	os._exit(code)


if __name__ == "__main__":
	run()

