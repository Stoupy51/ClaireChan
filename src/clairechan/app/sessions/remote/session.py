""" The engine of the remote control mode: one interactive `claude --remote-control` per live conversation, each in a hidden
pseudo-terminal, which Claude's own apps follow and drive. Its permission dialogs are answered by voice through the
`PermissionRequest` hook. """
# Imports
import secrets
import threading
import time
from collections.abc import Sequence
from functools import partial
from pathlib import Path
from typing import ClassVar, override

import pyte
import stouputils as stp
from PySide6.QtCore import Qt, QTimer, Signal, SignalInstance
from stouputils.typing import JsonDict
from winpty import PtyProcess

from clairechan.app.sessions import session
from clairechan.app.sessions.prompt import CLAIRE, SESSION_RULES, with_pictures
from clairechan.app.sessions.remote import turns
from clairechan.app.sessions.remote.answers import settle, wait_for_answer
from clairechan.app.sessions.remote.measure import measure_copy
from clairechan.app.sessions.remote.workers import work
from clairechan.app.sessions.session import Session
from clairechan.claude_code import effort, environment, hooks, stream, terminal
from clairechan.conversations.accounts import Account
from clairechan.conversations.permission import answered
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import asked_of
from clairechan.hub_protocol.pictures import in_reply

# Constants
COLUMNS, ROWS = 200, 50
""" The size of the hidden terminal, wide enough that the dialogs Claude Code draws keep their lines whole. """
SUBMIT_WAIT_MS: int = 15_000
""" How long a typed prompt may take to start a turn before the session counts as stuck on something on its screen. """
START_WAIT_MS: int = 60_000
""" How long Claude Code may take to print the session's link before what its hidden screen shows counts as what holds it. """
ENDLESS_S: float = 24 * 3600.0
""" How long a permission request waits when the config sets no limit. The hook needs a timeout: a day outlasts any request,
and stays far below what a timer holds (24 days). Then Claude Code's own dialog asks it. """
LONGEST_MS: int = 2**31 - 1
""" The longest a QTimer waits, some 24 days: a longer limit is cut to it. """
MARGIN_S: float = 10.0
""" How much longer than its request waits the hook's timeout is, so that the app always answers it first. """
ESCAPE: str = "\x1b"
READY_POLL_MS: int = 500
""" How often a prompt sent before Claude Code is ready checks again whether it is. """
INTRO: str = CLAIRE + (
	"ClaireChan started this Claude Code session hidden in a pseudo-terminal, with Remote Control and the auto permission mode, "
	"as one of the user's conversations, which they start, name and switch between by voice. It resumes it each time it starts, "
	"and follows it through hooks to animate your avatar on the screen. "
	"Prompts also come from the Remote Control, on claude.ai or in the Claude app on the user's phone.\n"
) + SESSION_RULES
""" What the app tells the session about itself, before the user's additions from the config. """


# Classes
@stp.inheritable
class RemoteSession(Session):
	""" Claude Code as the user would run it in a terminal, typed into: Remote Control shows it on their other devices. """
	intro = INTRO
	events = (*hooks.EVENTS, hooks.PERMISSION_REQUEST)
	engine_settings: ClassVar[JsonDict] = {"inputNeededNotifEnabled": True}
	""" Remote Control notifies the user's phone when Claude Code waits for them. """
	terminal = True
	linked = Signal(object, str)
	""" Remote Control's address, shown on the hidden screen of a pseudo-terminal, read on the thread that reads it. """
	ended = Signal(object)
	""" A pseudo-terminal ended, seen by the thread that reads it. """
	turn_read = Signal(object)
	""" What a thread read of a turn that ended (`turns.Read`), applied on the Qt thread. """
	blocked = Signal(object, object)
	""" The screen offers to allow a call auto mode blocked: the pseudo-terminal, then what `terminal.blocked_call` read. """

	@override
	def launch(self, options: list[str], folder: Path, variables: dict[str, str]) -> None:
		self.submitted = 0
		""" How many prompts started a turn. """
		self.requests: set[str] = set()
		""" The permission requests of this session whose hook waits for the user's answer. """
		self.waits: dict[str, QTimer] = {}
		""" What ends the wait of each of them, on the Qt thread. """
		self.screen_lock = threading.Lock()
		self.saying: dict[str, str] = {}
		""" What the messages still being written said so far, by their id. """
		self.blocked_request, self.blocked_call = "", ("", "")
		# The reader thread only posts to these, which run on the Qt thread: connected before it starts, and once
		self.linked.connect(self.on_linked, Qt.ConnectionType.UniqueConnection)
		self.ended.connect(self.on_ended, Qt.ConnectionType.UniqueConnection)
		self.turn_read.connect(self.on_turn_read, Qt.ConnectionType.UniqueConnection)
		self.blocked.connect(self.on_blocked, Qt.ConnectionType.UniqueConnection)
		self.started.clear()
		name = terminal.session_name(self.conversation.title)
		argv = [*terminal.UTF8, *session.COMMAND, "--remote-control", name, *options]
		self.pty = PtyProcess.spawn(argv, cwd=str(folder), env=variables, dimensions=(ROWS, COLUMNS))
		terminal.lower_priority(self.pty.pid)
		self.screen = pyte.Screen(COLUMNS, ROWS)
		""" What the terminal shows, rebuilt from its output: Claude Code only redraws the characters that change. """
		work(self, partial(self.read_output, self.pty, self.screen), "terminal")
		QTimer.singleShot(START_WAIT_MS, partial(self.check_started, self.pty))

	@override
	def hook_timeouts(self) -> dict[str, float]:
		return {hooks.PERMISSION_REQUEST: (self.permission_wait_s or ENDLESS_S) + MARGIN_S}

	def read_output(self, pty: PtyProcess, screen: pyte.Screen) -> None:
		""" Renders the terminal's output, read continuously so the session never blocks on a full pipe, and posts what it shows
		to the Qt thread, which owns the session. It closes the terminal's two sockets once Claude Code ended. """
		output_stream = pyte.Stream(screen)
		resume_answered, linked, call, chosen = False, False, None, None
		try:
			while pty.isalive():
				try:
					output = pty.read(4096)
				except EOFError:
					break
				with self.screen_lock:
					output_stream.feed(output)
				shown = self.text()
				# Enter picks its first option, "Resume from summary", which Claude Code recommends
				if not resume_answered and terminal.asks_to_resume(shown):
					resume_answered = True
					pty.write("\r")
				chosen = self.answer_account(pty, shown, chosen)
				if not linked and (url := terminal.ready_url(shown, chosen)) is not None:
					linked = True
					self.linked.emit(pty, url)

				# Posted when it appears: the notice stays on screen over many reads
				drawn, call = call, terminal.blocked_call(shown)
				if call and call != drawn:
					self.blocked.emit(pty, call)

			self.ended.emit(pty)
		finally:
			# pywinpty's close() does nothing once isalive() saw the end, which leaves its sockets to the garbage collector
			pty.closed = False
			pty.close(force=True)

	@staticmethod
	def answer_account(pty: PtyProcess, shown: str, chosen: str | None) -> str | None:
		""" Leads the dialogs about a session of another account to its copy, one key per option as they stay over many reads.
		Gives the last option they had chosen, `chosen` being the one before. """
		if (choice := terminal.account_choice(shown)) is None or choice == chosen:
			return chosen
		pty.write(terminal.ACCOUNT_KEYS[choice])
		return choice

	def on_linked(self, pty: PtyProcess, url: str) -> None:
		""" Claude Code started, unless that one was replaced by the one a restart started since. """
		if pty is self.pty:
			self.link = url
			self.started.set()

	def on_ended(self, pty: PtyProcess) -> None:
		""" A death, unless the app closed that Claude Code or the one a restart started since replaced it. """
		if pty is self.pty and pty is not self.closed:
			self.happened.emit(self, to_hub.Died())

	def on_blocked(self, pty: PtyProcess, call: tuple[str, str]) -> None:
		""" Asks the user about a blocked call, which no hook tells, so that only the hub can show it to another device. """
		if pty is not self.pty or not self.hub_listens or (call == self.blocked_call and self.blocked_request in self.requests):
			return
		self.blocked_request, self.blocked_call = secrets.token_hex(8), call
		self.requests.add(self.blocked_request)
		tool_input = {"command": call[1], "description": f"Blocked by auto mode: {call[0]}"}
		self.happened.emit(self, stream.Asked(self.blocked_request, "Bash", tool_input))
		self.happened.emit(self, asked_of(self.blocked_request, "Bash", tool_input))

	def check_started(self, pty: PtyProcess) -> None:
		if pty is self.pty and pty is not self.closed and not self.started.is_set():
			self.stuck.emit(self, terminal.bottom(self.text()))

	def text(self) -> str:
		with self.screen_lock:
			return terminal.screen_text(self.screen)

	@override
	def on_hook(self, event: hooks.Event) -> None:
		super().on_hook(event)
		told = turns.told_by(event, self.saying)
		if isinstance(told, to_hub.Reply) and "![" in told.text and self.hub_listens:
			work(self, partial(self.show_reply, told.text, folder_of(self.conversation.cwd)), "reply")
		elif told:
			self.happened.emit(self, told)
		match event:
			case hooks.UserPromptSubmit():
				self.submitted += 1
			# What a turn used and where it ended is for the hub only
			case hooks.Stop(cwd=folder, transcript_path=transcript) if self.hub_listens:
				work(self, partial(self.read_turn, Path(folder), Path(transcript), limits_of=turns.limits_due(self.account)), "turn")
			case hooks.PermissionRequest(request=request, tool_name=tool, tool_input=tool_input):
				self.requests.add(request)
				wait_ms = min(round((self.permission_wait_s or ENDLESS_S) * 1000), LONGEST_MS)
				self.waits[request] = timer = QTimer(self, singleShot=True, interval=wait_ms)
				timer.setObjectName(request)
				timer.timeout.connect(self.on_wait_ended)
				timer.start()
				self.happened.emit(self, stream.Asked(request, tool, tool_input))
				self.happened.emit(self, asked_of(request, tool, tool_input))
			case _:
				# The terminal follows the prompts it typed and the dialogs it answers
				pass

	@override
	def send(self, prompt: str, images: Sequence[stream.Image] = ()) -> None:
		""" Types the prompt, the pictures pasted along saved as files that it names, since a terminal takes text only. """
		prompt = with_pictures(self.before_prompt(prompt), images)
		self.taking = True
		# Typed before Claude Code draws its prompt, the keys would be lost
		if not self.started.is_set():
			QTimer.singleShot(READY_POLL_MS, partial(self.send, prompt))
			return
		self.pty.write(prompt)
		QTimer.singleShot(terminal.PASTE_DELAY_MS, partial(self.pty.write, "\r"))
		# No hook tells a slash command was taken, which runs without a turn, nor a prompt typed during a turn, which joins it
		if not prompt.startswith("/") and not self.busy:
			QTimer.singleShot(SUBMIT_WAIT_MS, partial(self.check_submitted, self.submitted))

	def show_reply(self, text: str, folder: Path) -> None:
		self.happened.emit(self, to_hub.Reply(text=text, images=in_reply(text, folder)))

	def read_turn(self, folder: Path, transcript: Path, *, limits_of: Account | None) -> None:
		""" Reads what a turn left, on a thread of its own, and posts it: it writes nothing of the session. """
		self.turn_read.emit(turns.read(folder, transcript, limits_of=limits_of))

	def on_turn_read(self, read: turns.Read) -> None:
		""" Tells what a turn used, where it ended and the plan's limits, which a thread read. """
		self.context, self.model = read.context, read.model or self.model
		level = read.effort or self.choice.effort or effort(self.model, self.account.config)
		for told in turns.told_after(read, self.context, self.model, level, self.account.name):
			self.happened.emit(self, told)

	def check_submitted(self, submitted_before: int) -> None:
		if self.submitted == submitted_before and self.taking:
			self.stuck.emit(self, terminal.bottom(self.text()))

	@override
	def stop(self) -> None:
		""" Presses Escape, which interrupts the running turn without its Stop hook, and drops a typed prompt that started none. """
		if not self.occupied:
			return
		self.busy = self.taking = False
		self.pty.write(ESCAPE)
		self.active_at = time.monotonic()
		self.stopped.emit(self)

	@override
	def background(self) -> None:
		self.pty.write(terminal.BACKGROUND)

	@override
	def measure(self) -> None:
		""" Asks a copy of the conversation with the same options, as the terminal has no pipe to ask on. """
		if self.transcript:
			env, tell = environment(self.account.config, self.account.token), partial(self.happened.emit, self)
			copy = partial(measure_copy, Path(self.transcript).stem, folder_of(self.conversation.cwd), env, tell, self.options)
			work(self, copy, "context")

	@override
	def answer(self, request: str, tool_input: JsonDict, *, allowed: bool | None, answers: dict[str, str] | None = None) -> None:
		if timer := self.waits.pop(request, None):
			timer.stop()
			timer.deleteLater()
		self.requests.discard(request)
		settle(request, answered(tool_input, answers) if answers else tool_input, allowed=allowed)
		# A blocked call has no hook to settle: keys answer it while the screen offers it, and its retry may open with no prompt
		if allowed and request == self.blocked_request and terminal.blocked_call(self.text()) == self.blocked_call:
			self.pty.write(terminal.ALLOW_ONCE)
			self.busy = True
		if allowed is not None:
			self.happened.emit(self, to_hub.Answered(request=request))

	def on_wait_ended(self) -> None:
		""" Gives up on the request the timer is named after, which Claude Code's own dialog then asks. A `partial` of the session
		kept by its own timer would make a cycle, which the garbage collector may free on any thread, where Qt crashes. """
		request = self.sender().objectName()
		self.answer(request, {}, allowed=None)
		self.happened.emit(self, to_hub.Expired(request=request))

	@override
	def close(self) -> None:
		for request in list(self.requests):
			self.answer(request, {}, allowed=None)
		self.closed = self.pty
		super().close()

	@override
	@staticmethod
	def wait(relay: SignalInstance, conversation_id: str, event: hooks.Event) -> bytes | None:
		return wait_for_answer(relay, conversation_id, event) if isinstance(event, hooks.PermissionRequest) else None

	@override
	def pid(self) -> int:
		# Killed outright: on a clean exit, Remote Control archives the session, which drops it from claude.ai's list
		return self.pty.pid

