""" What the hub asks of the PC app's core, while `runner.token` exists: the conversations the phone sends run in her own
sessions, with her tools, her avatar and her voice, and what every conversation does, spoken ones included, is told to the hub. """
# Imports
import math
import threading
import time
from pathlib import Path
from typing import TYPE_CHECKING, Protocol, assert_never

import stouputils as stp
from PySide6.QtCore import QObject, Signal
from stouputils.typing import JsonDict

from clairechan.app.hub_link.link import MACHINE, HubLink
from clairechan.app.sessions.prompt import with_pictures
from clairechan.app.sessions.session import Session
from clairechan.claude_code import PROBE_FLAGS, PROJECTS, Choice, effort, hooks, panels, transcripts
from clairechan.claude_code.usage import Spent, spent_in_transcript
from clairechan.conversations import usage_log
from clairechan.conversations.registry import Conversation, Registry, folder_of
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.connection import images_of
from clairechan.hub_protocol.events import COMPACTED, STOPPED, asked_of, branch_of, outcome_of, place_of, shortened, usage_of
from clairechan.link import PEER, to_core, to_face

if TYPE_CHECKING:
	# Imported at run time, its audio libraries set COM's thread mode before `voice.mixer` can, and the app fails to start
	from clairechan.voice.listener import Listener

# Constants
TRANSCRIPT_WAIT_S: float = 10.0
""" How long the end of a remote control turn may take to reach its transcript after its Stop hook, before it is read as it is. """
TRANSCRIPT_POLL_S: float = 0.5
LIMITS_EVERY_S: float = 300.0
""" How long the plan's limits read from `/usage` stay current, each read starting a `claude` for a few seconds. """
CHILD_PREFIX: str = "child-"
""" Put before the id `claude --bg` gives a child session to make its conversation's id on the hub. """


# Classes
class Core(Protocol):
	""" What the bridge needs of the app's core. """
	registry: Registry
	sessions: dict[str, Session]
	listener: Listener
	permissions: dict[int, tuple[Session, str, JsonDict]]

	def session_of(self, conversation: Conversation) -> Session: ...

	def on_verdict(self, number: int, allowed: bool | None, answers: dict[str, str] | None = None) -> None: ...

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
		self.known: dict[str, to_runner.Listed] = {}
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

	def on_message(self, message: to_runner.Message) -> None:
		match message:
			case to_runner.Prompt(conversation=conversation_id):
				conversation = self.core.registry.adopt(conversation_id, message.title, message.session, message.cwd)
				text = message.text
				self.choose(conversation, Choice.offered(message.model, message.effort))
				session = self.core.session_of(conversation)
				# One back from another machine, or that its session does not resume, such as a phone's, is told what was said
				if message.history and (message.moved or (not resumes(session) and conversation_id not in self.told)):
					text = message.history + text
				elif resumes(session) and (notice := message.notice):
					text = notice + text
				self.told.add(conversation_id)
				self.from_hub.setdefault(conversation_id, []).append(text)
				session.send(text, images_of(message.images))
			case to_runner.ChildPrompt(conversation=conversation_id):
				text = with_pictures(message.text, images_of(message.images))
				PEER.send(to_face.TellChild(id=conversation_id.removeprefix(CHILD_PREFIX), text=text))
			case to_runner.Model(conversation=conversation_id) if conversation := self.core.registry.get(conversation_id):
				self.choose(conversation, Choice.offered(message.model, message.effort))
			case to_runner.Verdict(conversation=conversation_id, request=request, allowed=allowed, answers=answers):
				self.on_verdict(conversation_id, request, allowed, answers)
			case to_runner.Rename(conversation=conversation_id) if conversation := self.core.registry.get(conversation_id):
				conversation.title = message.title
				self.core.registry.save()
			case to_runner.Forget(conversation=conversation_id):
				self.told.discard(conversation_id)
				self.core.forget(conversation_id)
			case to_runner.Focus(conversation=""):
				self.core.detach()
			case to_runner.Focus(conversation=wanted) if conversation := self.core.registry.get(wanted) or self.taken(wanted):
				self.core.listen_to(conversation)
			case to_runner.Conversations() | to_runner.Conversation() | to_runner.CopyWanted() | to_runner.Carried():
				self.on_copies(message)
			case to_runner.Deleted(conversation=conversation_id):
				self.known.pop(conversation_id, None)
				self.child_sessions.pop(conversation_id, None)
			case to_runner.Stop(conversation=conversation_id) if conversation := self.core.registry.get(conversation_id):
				self.held.pop(conversation_id, None)
				session = self.core.session_of(conversation)
				# A turn the hub still thinks runs, though it ended without telling it, is ended there at once
				session.stop() if session.occupied else self.on_stopped(conversation)
			case to_runner.Context(conversation=conversation_id):
				self.measure(conversation_id)
			case to_runner.MatrixSet(path=path, on=on):
				self.core.set_switch(path, on)
			case to_runner.Unqueue(conversation=conversation_id, key=key):
				held = self.held.get(conversation_id, [])
				self.held[conversation_id] = [(number, text) for number, text in held if number != key]
			case (
				to_runner.Model() | to_runner.Rename() | to_runner.Focus() | to_runner.Stop() | to_runner.Locate() | to_runner.Held()
				| to_runner.Copied() | to_runner.Copy() | to_runner.Uncopy() | to_runner.Carry()
			):
				# Of a conversation the PC does not hold, or kept and answered by the link before it reaches the Qt thread
				pass
			case _:
				assert_never(message)

	def on_copies(self, message: to_runner.Conversations | to_runner.Conversation | to_runner.CopyWanted | to_runner.Carried) -> None:
		""" Follows the hub's list of conversations, has the copies it asks for brought up to date, and makes the PC's
		a conversation that moved to it with its copy, which her session resumes. """
		match message:
			case to_runner.Conversations(conversations=entries):
				self.known = {entry.id: entry for entry in entries}
				for entry in self.known.values():
					self.copy_terminal(entry)
			case to_runner.Conversation():
				self.known[message.id] = message
			case to_runner.CopyWanted(conversation=conversation_id):
				self.copy(conversation_id)
			case to_runner.Carried(conversation=conversation_id, session=session, cwd=cwd):
				title = self.known[conversation_id].title if conversation_id in self.known else ""
				conversation = self.core.registry.adopt(conversation_id, title, session, cwd)
				conversation.session, conversation.cwd = session, cwd
				self.core.registry.save()
			case _:
				assert_never(message)

	def copy(self, conversation_id: str) -> None:
		""" Has the hub's copy of a conversation the PC holds brought up to date: one of hers, a child session's or a terminal's. """
		conversation = self.core.registry.get(conversation_id)
		child = self.child_sessions.get(conversation_id, {})
		session = (conversation.session if conversation else "") or str(child.get("session") or "") or conversation_id
		live = self.core.sessions.get(conversation_id)
		found = transcripts.sessions(session, live.account.projects if live else None) or transcripts.sessions(session)
		cwd = (conversation.cwd if conversation else "") or str(child.get("cwd") or "")
		cwd = cwd or (entry.cwd if (entry := self.known.get(conversation_id)) else "")
		if found:
			self.link.copy_later(conversation_id, found[0], cwd)

	def copy_terminal(self, entry: to_runner.Listed) -> None:
		""" Has the hub's copy of a session started in a terminal of the PC brought up to date, which her app follows nowhere else. """
		if entry.runner == MACHINE and not entry.child and not self.core.registry.get(entry.id):
			self.copy(entry.id)

	def choose(self, conversation: Conversation, choice: Choice) -> None:
		""" Keeps the model and effort picked on the hub. A session started with others is closed once it runs nothing,
		the next prompt starting it again with these. """
		if choice != conversation.choice:
			conversation.model, conversation.effort = choice.model, choice.effort
			self.core.registry.save()
		if (session := self.core.sessions.get(conversation.id)) and session.choice != choice and not session.occupied:
			self.core.drop(session)

	def measure(self, conversation_id: str) -> None:
		""" Has the conversation's running session tell what fills its context. """
		if session := self.core.sessions.get(conversation_id):
			session.measure()

	def on_verdict(self, conversation_id: str, request: str, allowed: bool, answers: dict[str, str] | None) -> None:
		""" Answers a permission request from another device, and has her face stop asking it. """
		for number, (session, asked, _tool_input) in list(self.core.permissions.items()):
			if session.conversation.id == conversation_id and asked == request:
				self.core.on_verdict(number, allowed, answers)
				self.settled.emit(number)

	def others(self) -> list[to_runner.Listed]:
		""" The hub's conversations that are not the PC's yet, the last used first. """
		return sorted(
			(entry for entry in self.known.values() if not entry.child and not self.core.registry.get(entry.id)),
			key=lambda entry: -entry.updated,
		)

	def taken(self, conversation_id: str) -> Conversation | None:
		""" A conversation of the hub, made the PC's, None when the hub never told it. """
		return self.take(entry) if (entry := self.known.get(conversation_id)) else None

	def take(self, entry: to_runner.Listed) -> Conversation:
		""" A conversation of the hub, made the PC's: its session and folder kept, so that it resumes where it ran. """
		conversation = self.core.registry.adopt(entry.id, entry.title, entry.session, entry.cwd)
		self.choose(conversation, Choice.offered(entry.model, entry.effort))
		return conversation

	def take_back(self, conversation: Conversation) -> None:
		""" Readies a conversation another machine holds for the prompt the PC is about to send it, as a move to the PC would:
		the copy of it the hub passed on put where her session resumes it, when it holds more than the PC's own transcript,
		the session started again if it ran, and the PC's files sent whole to the hub from then on. """
		live = self.core.sessions.get(conversation.id)
		if (entry.runner if (entry := self.known.get(conversation.id)) else "") in ("", MACHINE) or (live and live.occupied):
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

	def on_child(self, child: to_core.Child) -> None:
		""" Tells the hub what a child session her face follows has done since the last time. All of its events are kept,
		told again once reconnected. """
		conversation_id = CHILD_PREFIX + child.id
		message: JsonDict = {
			"conversation": conversation_id, "title": child.name, "state": child.state,
			"session": child.session, "cwd": child.cwd, "start": child.start, "events": child.events,
		}
		known: list[JsonDict] = self.child_sessions.get(conversation_id, {}).get("events", [])
		self.child_sessions[conversation_id] = {**message, "start": 0, "events": known[:child.start] + child.events}
		self.link.send("child", **message)
		if child.state != "running":
			self.copy(conversation_id)

	def on_child_refused(self, child: to_core.ChildRefused) -> None:
		self.link.tell(CHILD_PREFIX + child.id, "failed", text=child.text)

	def on_renamed(self, conversation: Conversation) -> None:
		self.link.send("adopt", conversation=conversation.id, title=conversation.title)

	def on_hook(self, conversation: Conversation, event: hooks.Event) -> bool:
		""" Tells the hub a turn's prompt, tool calls and reply, the prompt only when it came another way than the hub.
		Says whether the turn that ends came from the hub, which her face then does not announce on the PC. """
		match event:
			case hooks.UserPromptSubmit(prompt=prompt):
				if took_sent(self.from_hub.get(conversation.id, []), prompt):
					self.remote.add(conversation.id)
					return False
				self.remote.discard(conversation.id)
				self.link.send("adopt", conversation=conversation.id, title=conversation.title)
				if conversation.id == self.core.registry.focused != self.voice:
					self.voice = conversation.id
					self.link.send("focus", conversation=conversation.id)
				origin = self.origin_of(conversation, prompt)
				heard = self.core.listener.corrector.heard_as(prompt)
				extra = {name: value for name, value in (("origin", origin), ("heard", heard)) if value}
				self.link.tell(conversation.id, "prompt", text=prompt, **extra)
			case hooks.PreToolUse(tool_name=tool, tool_input=tool_input, tool_use_id=use):
				self.release(conversation)
				self.link.tell(conversation.id, "tool", tool=tool, input=shortened(tool_input), use=use)
			case hooks.PostToolUse() | hooks.PostToolUseFailure() if result := hooks.result_of(event):
				self.link.tell(conversation.id, "result", **outcome_of(result))
			case hooks.MessageDisplay():
				self.tell_said(conversation, event)
			case hooks.Stop():
				self.release(conversation)
				self.on_stop(conversation, event)
				return conversation.id in self.remote
			case hooks.StopFailure(error=error):
				self.release(conversation)
				self.link.tell(conversation.id, "failed", text=error)
				return conversation.id in self.remote
			# A /compact asked for is no turn of the model: no hook but this one ends it
			case hooks.PostCompact(trigger=trigger) if trigger != "auto":
				self.release(conversation)
				sent = self.from_hub.get(conversation.id, [])
				self.from_hub[conversation.id] = [text for text in sent if not text.startswith("/compact")]
				self.link.tell(conversation.id, "reply", text=COMPACTED)
			case hooks.PostToolUse() | hooks.PostToolUseFailure() | hooks.PostCompact():
				# A tool call that returned no picture, nor failed, and a compaction by Claude Code itself
				pass
			case hooks.SubagentStart() | hooks.SubagentStop() | hooks.PreCompact() | hooks.PermissionRequest():
				# The hub follows the turns, not the agents, the compactions nor the permission dialogs
				pass
			case _:
				assert_never(event)
		return False

	def tell_said(self, conversation: Conversation, event: hooks.MessageDisplay) -> None:
		""" Tells the hub a text she wrote between two tool calls, once its last piece came. """
		text = self.saying.pop(event.message_id, "") + event.delta
		if not event.final:
			self.saying[event.message_id] = text
		elif text.strip():
			self.link.tell(conversation.id, "said", text=text.strip())

	def on_stop(self, conversation: Conversation, event: hooks.Stop) -> None:
		""" Tells the hub a turn's reply, where it ended and what it used, and has the conversation's copy brought up to date. """
		session = self.core.session_of(conversation)
		if session.terminal:
			ended = (session, Path(event.cwd), Path(event.transcript_path))
			threading.Thread(target=self.tell_terminal_turn, args=ended, daemon=True, name="turn").start()
		else:
			level = session.choice.effort or effort(session.account.config)
			told = (conversation.id, Path(event.cwd), session.model, level)
			threading.Thread(target=self.tell_place, args=told, daemon=True, name="place").start()
		self.link.tell(conversation.id, "reply", text=event.last_assistant_message or "")
		self.measure(conversation.id)
		if event.transcript_path:
			self.link.copy_later(conversation.id, Path(event.transcript_path), event.cwd)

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
			spent, session.context, model = spent_in_transcript(transcripts.last_turn(transcript))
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

	def on_spent(self, session: Session, spent: Spent) -> None:
		self.link.tell(session.conversation.id, "usage", **usage_of(spent, session.context, session.model, session.account.name))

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


def resumes(session: Session) -> bool:
	""" Whether the session resumes its conversation, as `Session.resume` decides, so that it needs no history of it. """
	conversation = session.conversation
	return bool(conversation.session or transcripts.sessions(conversation.id, session.account.projects))

