""" ClaireChan's core: her Claude Code conversations, her ears and her voice, which carry out what her face asks.

`Core` relays what each side tells the other. The process that builds it, and starts her face beside it, is `process.py`.
"""
# Imports
import base64
import logging
import re
import threading
import time
import webbrowser
from functools import partial
from typing import assert_never

import stouputils as stp
from PySide6.QtCore import QCoreApplication, QFileSystemWatcher, QObject, QTimer
from stouputils.typing import JsonDict

from clairechan import i18n, matrix, modules, parts, updater
from clairechan.app.face_process import Face, restart
from clairechan.app.hub_link import bridge, link
from clairechan.app.sessions.hook_server import HookServer
from clairechan.app.sessions.mcp_server import ActionServer
from clairechan.app.sessions.session import DENIED, Session
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import hooks as claude_hooks, mcp_servers, stream, transcripts, usage
from clairechan.config import USER_CONFIG, Config
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.permission import answered
from clairechan.conversations.registry import Conversation, Registry, full_listing, name, pick, title_of
from clairechan.i18n import tr
from clairechan.link import PEER, Reply, to_core, to_face
from clairechan.modules import skins
from clairechan.paths import ROOT
from clairechan.voice import mixer
from clairechan.voice.listener import Listener
from clairechan.voice.meeting import MEETING
from clairechan.voice.speech import Voice

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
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
CLAUDE_CODE_WEB: str = "https://claude.ai/code"
""" Where a click on her goes while her session has no Remote Control link yet. """


# Classes
@stp.inheritable
class Core(QObject):
	""" Carries out what her face asks of her conversations, her ears and her voice. """

	def __init__(
		self, face: Face, hooks: HookServer, tools: ActionServer, listener: Listener, voice: Voice, hub: link.HubLink | None = None,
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
		self.hub = parts.part("hub_bridge", bridge.HubBridge)(hub, self) if hub else None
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

	def on_message(self, message: to_core.Message) -> None:
		match message:
			case to_core.Hello() as offer:
				self.take_tools(offer)
				PEER.send(to_face.Welcome(tools_url=self.tools.urls["child"], terminal=self.engine.terminal, phone=bool(self.hub)))
				self.face.on_hello()
				self.tell_problems()
			case to_core.Tools() as offer:
				self.take_tools(offer, live=True)
			case to_core.Type(text=text, origin=origin):
				self.type(text, origin)
			case to_core.RestartSession():
				self.restart_sessions()
			case to_core.Interrupt():
				if session := self.sessions.get(self.registry.focused):
					session.stop()
			case to_core.OpenSession():
				webbrowser.open(self.focused().link or CLAUDE_CODE_WEB)
			case to_core.Compact():
				if session := self.sessions.get(self.registry.focused):
					session.compact()
			case to_core.Converse(ask=ask, op=op, value=value):
				PEER.send(Reply(to=ask, text=self.on_conversation(op, value)))
			case to_core.Say(text=text, style=style):
				self.voice.say(text, style)
			case to_core.Hush():
				self.voice.hush()
			case to_core.Volume(value=volume):
				self.voice.volume = volume
			case to_core.Asking(on=on, questions=questions):
				self.listener.asking = on
				self.listener.questions = questions
			case to_core.Cancel():
				self.listener.cancel()
			case to_core.Verdict(request=request, allowed=allowed, answers=answers):
				self.on_verdict(request, allowed, answers)
			case to_core.Meeting(ask=ask, on=on):
				PEER.send(Reply(to=ask, text=start_meeting() if on else MEETING.stop()))
			case to_core.Child():
				if self.hub:
					self.hub.on_child(message)
			case to_core.ChildRefused():
				if self.hub:
					self.hub.on_child_refused(message)
			case to_core.AgentsLogged():
				if self.hub:
					self.hub.tell_agent_usage()
			case to_core.Free():
				self.apply_when_free()
			case to_core.Quit():
				shut_down(self)
			case to_core.RestartApp():
				QTimer.singleShot(RESTART_DELAY_MS, partial(restart, FULL_RESTART))
			case _:
				assert_never(message)

	def take_tools(self, offer: to_core.Offer, *, live: bool = False) -> None:
		""" Gives the sessions the tools her face offers, her ears the phrases of her actions, and the sessions the rules that deny
		the MCP servers and tools the matrix switched off, as the tool matrix leaves them.

		A session that holds no stream to be told, or whose rules changed, which it reads only as it starts, is started again:
		at once as her face starts, and once she has nothing running when the user switched the matrix (`live`).
		"""
		self.listener.phrases = {name: re.compile(phrase, re.IGNORECASE) for name, phrase in offer.phrases.items()}
		self.matrix = matrix.from_json(offer.matrix)
		self.groups = [matrix.Group(group.id, group.title, group.theme, tuple(group.servers), group.vital) for group in offer.groups]
		self.group_tools = {group.id: group.tools for group in offer.groups}
		rules_changed = self.deny()
		self.tell_servers()
		unheard = "main" in self.tools.offer(offer.tools)
		if not (unheard or rules_changed):
			return
		if live:
			PEER.send(to_face.RestartWanted())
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
		PEER.send(to_face.Servers(servers=self.servers, denied=list(DENIED)))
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
			PEER.send(to_face.RestartWanted())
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
		PEER.send(to_face.Focus(busy=self.focused().busy))
		if self.hub:
			self.hub.on_focus()

	def on_hook(self, conversation_id: str, event: claude_hooks.Event) -> None:
		""" Follows a session's hook event, which her face reacts to for the conversation her voice talks to. """
		if not (session := self.sessions.get(conversation_id)):
			return
		session.on_hook(event)
		conversation = session.conversation
		if event.session_id != conversation.session:
			conversation.session = event.session_id
			self.registry.save()
			if self.hub:
				self.hub.on_session(conversation)

		remote = self.hub.on_hook(conversation, event) if self.hub else False
		focused = conversation_id == self.registry.focused
		if focused:
			PEER.send(to_face.Hook(event=event))
		if isinstance(event, claude_hooks.TurnEnd):
			self.on_turn_end(session, event, focused=focused, remote=remote)

	def on_turn_end(self, session: Session, event: claude_hooks.TurnEnd, *, focused: bool, remote: bool) -> None:
		""" A turn ended: a reply of the conversation her voice talks to is kept for the corrections of the next requests,
		another conversation's is told to her face unless the hub told its user, and a rate limit changes the account. """
		if focused and not event.failed:
			self.listener.corrector.remember(self.listener.config.name, event.text)
		elif not focused and not remote:
			PEER.send(to_face.Background(title=name(session.conversation), reply=event.text, failed=event.failed))
		if event.failed and event.text == "rate_limit":
			self.on_rate_limit(session)
		elif self.changes_waiting and not focused:
			self.apply_when_free()

	def on_asked(self, session: Session, request: str, tool: str, tool_input: JsonDict) -> None:
		self.asked_count += 1
		number = self.asked_count
		self.permissions[number] = (session, request, tool_input)
		title = "" if session.conversation.id == self.registry.focused else name(session.conversation)
		PEER.send(to_face.Permission(request=number, tool=tool, input=tool_input, title=title))
		if self.hub:
			self.hub.on_asked(session.conversation, request, tool, tool_input)

	def on_verdict(self, number: int, allowed: bool | None, answers: dict[str, str] | None = None) -> None:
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
				PEER.send(to_face.PermissionExpired(request=number, open=True))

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
		PEER.send(to_face.AccountSwitched(account=account.name))

	def on_stopped(self, session: Session) -> None:
		""" Ends the stopped turn on the hub and, for the conversation her voice talks to, on her face. """
		if self.hub:
			self.hub.on_stopped(session.conversation)
		if session.conversation.id == self.registry.focused:
			PEER.send(to_face.Stopped())

	def on_stuck(self, session: Session, screen: str) -> None:
		""" Shows on her face what holds the hidden screen of the conversation her voice talks to. """
		if session.conversation.id == self.registry.focused:
			PEER.send(to_face.SessionStuck(screen=screen))

	def on_spent(self, session: Session, spent: usage.Spent) -> None:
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
		PEER.send(to_face.SessionLost())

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
				PEER.send(to_face.PermissionExpired(request=number))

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
			PEER.send(to_face.ModuleProblems(value=problems))


# Functions
def tell_settled(number: int) -> None:
	""" Tells her face that the permission request it asks was answered on another device. """
	PEER.send(to_face.Settled(request=number))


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


def shut_down(core: Core) -> None:
	""" Quits, after compacting a large conversation, so that the next start does not reread it all once its prompt cache expired. """
	session = core.sessions.get(core.registry.focused)
	if not session or session.busy or not session.compact():
		PEER.send(to_face.Quitting(compacting_s=0))
		QCoreApplication.quit()
		return
	PEER.send(to_face.Quitting(compacting_s=COMPACT_TIMEOUT_MS // 1000))
	session.compacted.connect(QCoreApplication.quit)
	QTimer.singleShot(COMPACT_TIMEOUT_MS, QCoreApplication.quit)

