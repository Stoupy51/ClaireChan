""" What the hub is told of the turns of a session whose engine tells nothing of them, a terminal's in the remote control mode:
its hooks give the tool calls, texts and replies, and what a turn that ended left in its transcript, in git and in `/usage`
is read on a thread of its own, as each may take seconds. That thread only reads: the Qt thread, which owns the session,
applies what it posts. """
# Imports
import math
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, assert_never

from PySide6.QtCore import QObject, Signal

from clairechan.app.hub_link.link import HubLink
from clairechan.app.sessions.session import Session
from clairechan.claude_code import PROBE_FLAGS, effort, hooks, panels, transcripts
from clairechan.claude_code.usage import Spent, spent_in_transcript
from clairechan.conversations.registry import Conversation
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import COMPACTED, branch_of, outcome_of, place_of, shortened, usage_of

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import Core

# Constants
TRANSCRIPT_WAIT_S: float = 10.0
""" How long the end of a remote control turn may take to reach its transcript after its Stop hook, before it is read as it is. """
TRANSCRIPT_POLL_S: float = 0.5
LIMITS_EVERY_S: float = 300.0
""" How long the plan's limits read from `/usage` stay current, each read starting a `claude` for a few seconds. """


# Classes
@dataclass(frozen=True)
class Read:
	""" What was read of a turn that ended. """
	folder: Path
	branch: str
	spent: Spent | None = None
	""" What the turn used, which only the remote control mode has to read in its transcript. """
	context: int = 0
	model: str = ""
	limits: dict[str, float] | None = None
	""" What the plan used of each window of its limits, from 0 to 1, when `/usage` was read. """


class RemoteTurns(QObject):
	""" Tells the hub the turns of the sessions whose engine does not, from their hooks. """
	turn_read = Signal(object, object)
	""" A thread read what a turn that ended left (`Read`), for the session it was of: applied on the Qt thread. """

	def __init__(self, link: HubLink, core: Core) -> None:
		super().__init__()
		self.link, self.core = link, core
		self.saying: dict[str, str] = {}
		""" What the messages still being written said so far, by their id. """
		self.limits_read: dict[str, float] = {}
		""" When each account's limits were last read from `/usage`, in `time.monotonic` seconds, by its name. """
		self.turn_read.connect(self.on_turn_read)

	def on_hook(self, conversation: Conversation, event: hooks.Event) -> None:
		""" Tells the hub a turn's tool calls, texts and reply. """
		match event:
			case hooks.PreToolUse(tool_name=tool, tool_input=tool_input, tool_use_id=use):
				self.link.tell(conversation.id, to_hub.Tool(tool=tool, input=shortened(tool_input), use=use))
			case hooks.PostToolUse() | hooks.PostToolUseFailure() if result := hooks.result_of(event):
				self.link.tell(conversation.id, outcome_of(result))
			case hooks.MessageDisplay():
				self.tell_said(conversation, event)
			case hooks.Stop():
				self.on_stop(conversation, event)
			case hooks.StopFailure(error=error):
				self.link.tell(conversation.id, to_hub.Failed(text=error))
			# A /compact asked for is no turn of the model: no hook but this one ends it
			case hooks.PostCompact(trigger=trigger) if trigger != "auto":
				self.link.tell(conversation.id, to_hub.Reply(text=COMPACTED))
			case hooks.UserPromptSubmit() | hooks.PostToolUse() | hooks.PostToolUseFailure() | hooks.PostCompact():
				# The prompt, which the bridge tells, a tool call that returned nothing to show, and a compaction by Claude Code itself
				pass
			case hooks.SubagentStart() | hooks.SubagentStop() | hooks.PreCompact() | hooks.PermissionRequest():
				# The hub follows the turns, not the agents, the compactions nor the permission dialogs
				pass
			case _:
				assert_never(event)

	def tell_said(self, conversation: Conversation, event: hooks.MessageDisplay) -> None:
		""" Tells the hub a text she wrote between two tool calls, once its last piece came. """
		text = self.saying.pop(event.message_id, "") + event.delta
		if not event.final:
			self.saying[event.message_id] = text
		elif text.strip():
			self.link.tell(conversation.id, to_hub.Said(text=text.strip()))

	def on_stop(self, conversation: Conversation, event: hooks.Stop) -> None:
		""" Tells the hub a turn's reply, then where it ended and what it used, read on a thread, and what fills the context. """
		session = self.core.session_of(conversation)
		transcript = Path(event.transcript_path) if session.terminal else None
		read = (session, Path(event.cwd), transcript)
		options = {"limits_due": session.terminal and self.limits_due(session)}
		threading.Thread(target=self.read_turn, args=read, kwargs=options, daemon=True, name="turn").start()
		self.link.tell(conversation.id, to_hub.Reply(text=event.last_assistant_message or ""))
		session.measure()

	def limits_due(self, session: Session) -> bool:
		""" Whether the plan's limits are read from `/usage` for this turn, at most each `LIMITS_EVERY_S` per account. """
		account = session.account
		# `/usage` reads the account Claude Code signs in with by default
		if account.config or time.monotonic() - self.limits_read.get(account.name, -math.inf) < LIMITS_EVERY_S:
			return False
		self.limits_read[account.name] = time.monotonic()
		return True

	def read_turn(self, session: Session, folder: Path, transcript: Path | None, *, limits_due: bool) -> None:
		""" Reads what a turn left, on a thread of its own, and posts it: it writes nothing of the bridge nor of the session. """
		self.turn_read.emit(session, read(folder, transcript, limits_due=limits_due))

	def on_turn_read(self, session: Session, read: Read) -> None:
		""" Tells the hub what a turn used, where it ended and the plan's limits, which a thread read. """
		if read.spent:
			session.context, session.model = read.context, read.model or session.model
			self.on_spent(session, read.spent)
		level = session.choice.effort or effort(session.account.config)
		self.link.tell(session.conversation.id, place_of(read.folder, read.branch, session.model, level))
		if read.limits:
			limits = to_hub.Limits(used=read.limits, allowed=max(read.limits.values()) < 1, account=session.account.name)
			self.link.tell(session.conversation.id, limits)

	def on_spent(self, session: Session, spent: Spent) -> None:
		self.link.tell(session.conversation.id, usage_of(spent, session.context, session.model, session.account.name))


# Functions
def read(folder: Path, transcript: Path | None, *, limits_due: bool) -> Read:
	""" What a turn that ended in `folder` left. The remote control mode has a `transcript`, which it waits to hold the turn's end,
	and reads the plan's limits from `/usage` when they are `limits_due`: what a headless session tells on its own lines. """
	if not transcript:
		return Read(folder, branch_of(folder))

	deadline = time.monotonic() + TRANSCRIPT_WAIT_S
	while True:
		spent, context, model = spent_in_transcript(transcripts.last_turn(transcript))
		if spent.duration_ms or time.monotonic() > deadline:
			break
		time.sleep(TRANSCRIPT_POLL_S)

	branch = branch_of(folder)
	if not (limits_due and (plan := panels.plan_usage(PROBE_FLAGS))):
		return Read(folder, branch, spent, context, model)
	return Read(folder, branch, spent, context, model, {"five_hour": plan.window.percent / 100, "seven_day": plan.week.percent / 100})

