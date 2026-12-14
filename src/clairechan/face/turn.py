""" The turn her session runs and the commands that wait to be typed into it, as its hook events tell them.

The phase says what the session does. The agents, the dialog on a terminal and the request she asks are kept apart from it:
agents outlive a turn, and the asker has states of its own.
"""
# Imports
import logging
import threading
from collections import deque
from enum import Enum, auto
from pathlib import Path

import msgspec
import stouputils as stp
from PySide6.QtCore import QObject, QTimer, Signal

from clairechan.claude_code import hooks
from clairechan.face.actions.agents.ending import Ending
from clairechan.face.actions.agents.service import describe_tool, log_usage
from clairechan.face.permission.asker import Asker
from clairechan.face.presence import Presence
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
NOTES: Path = APP_DATA / "sister_notes.json"
""" What `Turn.notes` holds, for the face that starts again. """
LONG_TASK_MS: int = 20_000
""" How long a turn runs before she shrinks to the pill. """
COMPACT_IDLE_MS: int = 55 * 60_000
""" Quiet time after which a large session is compacted, while its prompt cache (1 h on a subscription) still makes that cheap. """
NOTES_OPEN: str = "\n\n(Since your last turn:\n"
""" Opens what a command carries of the sister sessions that ended, after the words of whoever wrote it. """
DIALOG_TOOLS: frozenset[str] = frozenset({"AskUserQuestion", "ExitPlanMode"})
""" Tools that ask the user on screen, where typed keys would pick an answer instead of reaching the prompt. """


# Classes
class Phase(Enum):
	""" What the session does: nothing, a turn, a compaction the user asked for, or the app quitting, which is final. """
	FREE = auto()
	WORKING = auto()
	COMPACTING = auto()
	QUITTING = auto()


class Turn(QObject):
	""" The phase of the session, and when the next command may be typed into it. """
	send = Signal(str, str)
	""" A command to send, which Claude Code takes at the next step of a running turn, held while a permission is asked,
	and who wrote it when the app did, empty for the user. """
	idle = Signal()
	""" No hook for `COMPACT_IDLE_MS` and no turn running. """
	restart = Signal()
	""" The session starts again: settings it reads only at its start changed while she was free,
	or she was told to stop everything. """
	interrupt = Signal()
	""" She was told to stop everything while only the running turn of a headless session works: that turn alone stops. """
	prompted = Signal(str)
	""" A turn started from what the app typed: its prompt. """
	acting = Signal(str)
	""" The turn of the app uses a tool she has not shown: what it does. """
	streamed = Signal(str, bool)
	""" The text of the message Claude writes so far, and whether it goes on. """
	delegated = Signal()
	""" The first agent starts. """
	replied = Signal(str)
	""" The session's last message of a turn. """
	failed = Signal(str)
	""" A turn ended on an error. """
	compacted = Signal()
	""" A compaction the user asked for ended. """

	def __init__(self, asker: Asker, presence: Presence) -> None:
		super().__init__()
		self.asker = asker
		self.presence = presence
		self.phase = Phase.FREE
		self.commands: deque[tuple[str, str]] = deque()
		""" The commands waiting to be sent, each with who wrote it when the app did, empty for the user. """
		self.notes: list[str] = msgspec.json.decode(NOTES.read_bytes(), type=list[str]) if NOTES.exists() else []
		""" What sister sessions that ended did since her last turn, which the next command carries to her. """
		self.typed: list[str] = []
		""" What the app sent and whose turn has not started: prompts Claude Code makes itself stay off the bubble. """
		self.agents: set[str] = set()
		self.spoken = ""
		self.terminal = False
		""" Whether the session types commands into a terminal, as the remote control mode does. """
		self.dialog: str | None = None
		""" The tool showing a question on that terminal until it completes (`DIALOG_TOOLS`), None when none does. """
		self.restart_pending = False
		self.own_turn = False
		""" Whether the running turn started from what the app typed: tool calls of the others stay off the bubble. """
		self.worked = False
		""" Whether the turn used a tool, which makes her present the result rather than smile. """
		self.activity = ""
		self.message_id = ""
		self.message = ""
		self.long_task = QTimer(self)
		self.long_task.setSingleShot(True)
		self.long_task.setInterval(LONG_TASK_MS)
		self.long_task.timeout.connect(presence.shrink_unless_showing)
		self.idle_timer = QTimer(self)
		self.idle_timer.setSingleShot(True)
		self.idle_timer.setInterval(COMPACT_IDLE_MS)
		self.idle_timer.timeout.connect(self.on_idle)
		asker.asked.connect(self.on_asked)
		asker.settled.connect(self.on_settled)

	@property
	def busy(self) -> bool:
		return self.phase in (Phase.WORKING, Phase.COMPACTING)

	@property
	def held(self) -> bool:
		""" Whether a command waits: a permission is asked, a dialog takes the keys, or a compaction the user asked for runs. """
		return self.asker.pending is not None or self.dialog is not None or self.phase is Phase.COMPACTING

	def on_hook(self, event: hooks.Event) -> None:
		if self.phase is Phase.QUITTING:
			return
		self.idle_timer.start()
		match event:
			case hooks.UserPromptSubmit(prompt=prompt):
				self.on_prompt(prompt)
			case hooks.PreToolUse(tool_name=tool, tool_input=tool_input):
				if self.terminal and tool in DIALOG_TOOLS:
					self.dialog = tool
				self.on_tool(describe_tool(tool, tool_input))
			case hooks.PostToolUse(tool_name=tool) if tool == self.dialog:
				self.dialog = None
				self.flush()
			case hooks.PostToolUse(tool_name=tool, tool_input=tool_input):
				self.asker.on_tool_done(tool, tool_input)
			case hooks.MessageDisplay(message_id=message_id, delta=delta, final=final):
				self.on_text(message_id, delta, streaming=not final)
			case hooks.SubagentStart(agent_id=agent):
				if not self.agents:
					self.delegated.emit()
				self.agents.add(agent)
				self.presence.shrink_unless_showing()
			case hooks.SubagentStop(agent_id=agent, transcript_path=transcript):
				self.agents.discard(agent)
				threading.Thread(target=log_usage, args=(transcript, agent), daemon=True).start()
			case hooks.Stop(last_assistant_message=text, spoken=spoken):
				self.spoken = spoken or ""
				self.replied.emit(text or "")
				self.spoken = ""
			case hooks.StopFailure(error=error):
				self.failed.emit(error)
			# Claude Code compacts on its own during a turn, which stays busy
			case hooks.PreCompact(trigger=trigger) if trigger != "auto":
				self.phase = Phase.COMPACTING
			case hooks.PostCompact(trigger=trigger) if trigger != "auto":
				self.end()
				self.flush()
				self.compacted.emit()
			case hooks.ToolEvent() | hooks.PostToolUseFailure() | hooks.PreCompact() | hooks.PostCompact():
				pass

	def on_focus(self, *, busy: bool) -> None:
		""" Her voice talks to another conversation, which runs a turn or not: what was waiting for the last one is dropped. """
		self.commands.clear()
		self.typed.clear()
		self.agents.clear()
		if self.phase is not Phase.QUITTING:
			self.phase = Phase.WORKING if busy else Phase.FREE
		if busy:
			self.long_task.start()

	def on_permission_expired(self, number: int, *, left_open: bool) -> None:
		""" A permission request stops being asked: refused, or left open in Claude Code's dialog, which takes the keys until it is
		answered on another device. """
		if (request := self.asker.on_expired(number, left_open=left_open)) and left_open:
			self.dialog = request.tool

	def on_sister_ended(self, ending: Ending) -> None:
		""" A sister session ended: it starts a turn when she asked to be woken, else she learns it with her next one. """
		LOG.info("Child session finished: %s", ending.name)
		if ending.wake:
			self.queue(ending.wake_prompt, "child")
		else:
			self.notes.append(ending.note)
			self.save_notes()

	def queue(self, command: str, origin: str = "") -> None:
		""" Sends a command to the session as soon as it may be typed, at once when nothing holds it back. """
		self.commands.append((command, origin))
		self.flush()

	def flush(self) -> None:
		""" Sends the waiting commands, even during a turn: Claude Code takes each at its next step, within the turn. """
		while self.commands and not self.held:
			command, origin = self.commands.popleft()
			if self.notes and not command.startswith("/"):
				command += NOTES_OPEN + "\n".join(self.notes) + ")"
				self.notes.clear()
				self.save_notes()
			self.typed.append(command)
			# Joined to the running turn, the command gets its answer there, so the turn reaches the bubble from now on
			self.own_turn = self.own_turn or self.busy
			self.send.emit(command, origin)

	def save_notes(self) -> None:
		with stp.super_open(NOTES, "wb") as file:
			file.write(msgspec.json.encode(self.notes))

	def end(self) -> None:
		""" The turn is over, or was stopped: nothing runs and no dialog shows any more. Safe to call again. """
		if self.phase is not Phase.QUITTING:
			self.phase = Phase.FREE
		self.dialog = None
		self.long_task.stop()

	def stop_all(self) -> None:
		""" Drops the queued commands and what the session runs: a headless session without agents stops its turn and goes on,
		another starts again, which ends its agents too. """
		self.commands.clear()
		interrupt = not self.terminal and not self.agents
		self.agents.clear()
		self.end()
		if interrupt:
			self.interrupt.emit()
			return
		self.restart_pending = False
		self.restart.emit()

	def quit(self) -> None:
		""" The app quits: nothing the session does changes what she shows from now on. """
		self.phase = Phase.QUITTING
		self.presence.dismiss.stop()
		self.idle_timer.stop()

	def restart_if_wanted(self) -> None:
		""" Starts the session again if settings it reads only at its start changed, for it has nothing running now. """
		if self.restart_pending:
			self.restart_pending = False
			self.restart.emit()

	def on_prompt(self, prompt: str) -> None:
		""" A turn starts, sent by the app, or started by Claude Code itself. """
		LOG.info("Prompt: %s", prompt)
		if self.phase is not Phase.COMPACTING:
			self.phase = Phase.WORKING
		self.worked = False
		self.activity = ""
		self.presence.dismiss.stop()
		self.long_task.start()
		self.own_turn = prompt in self.typed
		if self.own_turn:
			self.typed.remove(prompt)
			self.prompted.emit(prompt.split(NOTES_OPEN)[0])

	def on_tool(self, activity: str) -> None:
		LOG.info("Action: %s", activity)
		self.worked = True
		if self.own_turn and activity != self.activity and self.asker.pending is None:
			self.acting.emit(activity)

	def on_text(self, message_id: str, delta: str, *, streaming: bool) -> None:
		self.message = self.message + delta if message_id == self.message_id else delta
		self.message_id = message_id
		self.streamed.emit(self.message, streaming)

	def on_asked(self) -> None:
		self.long_task.stop()

	def on_settled(self) -> None:
		""" She asks nothing, or the next request: the commands that waited may go. """
		if self.asker.pending is None:
			self.long_task.start()
		self.flush()

	def on_idle(self) -> None:
		if self.phase is Phase.FREE:
			self.idle.emit()

