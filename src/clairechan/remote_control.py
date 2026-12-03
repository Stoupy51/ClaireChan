""" The engine of the remote control mode: one interactive `claude --remote-control` in a hidden pseudo-terminal, which Claude's
own apps follow and drive, its permission dialogs answered by voice through the `PermissionRequest` hook. """
# Imports
import contextlib
import secrets
import threading
from concurrent.futures import Future, InvalidStateError
from functools import partial
from pathlib import Path
from typing import ClassVar, override

import pyte
from PySide6.QtCore import QObject, QTimer, Signal, SignalInstance
from stouputils.typing import JsonDict
from winpty import PtyProcess

from clairechan import session
from clairechan.claude_code import hooks, terminal
from clairechan.session import CLAIRE, REFUSED, SESSION_RULES, UNANSWERED, Session

# Constants
NAME: str = "ClaireChan"
""" The session's name in the Code list of Claude's apps. """
COLUMNS, ROWS = 200, 50
""" The size of the hidden terminal, wide enough that the dialogs Claude Code draws keep their lines whole. """
SUBMIT_WAIT_MS: int = 15_000
""" How long a typed prompt may take to start a turn before the session counts as stuck on something on its screen. """
ANSWER_WAIT_S: float = 60.0
""" How long a permission request posted by a hook waits for the spoken answer before it is refused, so that the turn goes on. """
WAITING: dict[str, Future[bool | None]] = {}
""" The permission requests whose hook waits for the user's answer, by the id `settle` takes. """
INTRO: str = CLAIRE + (
	"ClaireChan started this Claude Code session hidden in a pseudo-terminal, with Remote Control and the auto permission mode, "
	"as the user's only conversation. It resumes it each time it starts, and follows it through hooks to animate your avatar "
	"on the screen. Prompts also come from the Remote Control, on claude.ai or in the Claude app on the user's phone.\n"
) + SESSION_RULES
""" What the app tells the session about itself, before the user's additions from the config. """


# Classes
class Expiry(QObject):
	""" Tells the Qt thread which permission requests their hook refused for the user, who did not answer in time. """
	expired = Signal(str)


EXPIRY: Expiry = Expiry()


class RemoteSession(Session):
	""" Claude Code as the user would run it in a terminal, typed into: Remote Control shows it on their other devices. """
	intro = INTRO
	events = (*hooks.EVENTS, hooks.PERMISSION_REQUEST)
	hook_timeouts: ClassVar[dict[str, float]] = {hooks.PERMISSION_REQUEST: ANSWER_WAIT_S + 10}
	single = True
	terminal = True

	@override
	def launch(self, options: list[str], folder: Path, variables: dict[str, str]) -> None:
		self.submitted = 0
		""" How many prompts started a turn. """
		self.requests: set[str] = set()
		""" The permission requests of this session whose hook waits for the user's answer. """
		EXPIRY.expired.connect(self.on_expired)
		self.screen_lock = threading.Lock()
		# chcp 65001: without it the pseudo console feeds Claude Code accented letters in cp850
		argv = ["cmd.exe", "/c", "chcp", "65001", ">nul", "&&", *session.COMMAND, "--remote-control", NAME, *options]
		self.pty = PtyProcess.spawn(argv, cwd=str(folder), env=variables, dimensions=(ROWS, COLUMNS))
		self.screen = pyte.Screen(COLUMNS, ROWS)
		""" What the terminal shows, rebuilt from its output: Claude Code only redraws the characters that change. """
		threading.Thread(target=self.read_output, args=(self.pty, self.screen), daemon=True).start()

	def read_output(self, pty: PtyProcess, screen: pyte.Screen) -> None:
		""" Renders the terminal's output, read continuously so the session never blocks on a full pipe. """
		output_stream = pyte.Stream(screen)
		resume_answered = False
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
			if not self.started.is_set() and (url := terminal.session_url(shown)):
				self.link = url
				self.started.set()

		# Neither closed by the app nor replaced by the Claude Code a restart started since
		if self.alive and pty is self.pty:
			self.died.emit(self)

	def text(self) -> str:
		with self.screen_lock:
			return "\n".join(self.screen.display)

	@override
	def on_hook(self, event: JsonDict) -> None:
		super().on_hook(event)
		match event["hook_event_name"]:
			case "UserPromptSubmit":
				self.submitted += 1
			case hooks.PERMISSION_REQUEST:
				self.requests.add(event["request"])
				self.asked.emit(self, event["request"], event["tool_name"], event["tool_input"])
			case _:
				pass

	@override
	def send(self, prompt: str) -> None:
		self.pty.write(prompt)
		QTimer.singleShot(terminal.PASTE_DELAY_MS, partial(self.pty.write, "\r"))
		# No hook tells a slash command was taken, which runs without a turn, nor a prompt typed during a turn, which joins it
		if not prompt.startswith("/") and not self.busy:
			QTimer.singleShot(SUBMIT_WAIT_MS, partial(self.check_submitted, self.submitted))

	def check_submitted(self, submitted_before: int) -> None:
		if self.submitted == submitted_before:
			self.stuck.emit(self, terminal.bottom(self.text()))

	@override
	def answer(self, request: str, tool_input: JsonDict, allowed: bool | None) -> None:
		self.requests.discard(request)
		settle(request, allowed)

	def on_expired(self, request: str) -> None:
		if request in self.requests:
			self.requests.discard(request)
			self.expired.emit(self, request)

	@override
	def close(self) -> None:
		with contextlib.suppress(RuntimeError):
			EXPIRY.expired.disconnect(self.on_expired)
		super().close()

	@override
	@staticmethod
	def wait(relay: SignalInstance, conversation_id: str, event: JsonDict) -> bytes | None:
		return wait_for_answer(relay, conversation_id, event) if event["hook_event_name"] == hooks.PERMISSION_REQUEST else None

	@override
	def pid(self) -> int:
		# Killed outright: on a clean exit, Remote Control archives the session, which drops it from claude.ai's list
		return self.pty.pid


# Functions
def wait_for_answer(relay: SignalInstance, conversation_id: str, event: JsonDict) -> bytes:
	""" Relays a permission request with the id `settle` takes, and waits for the user's answer to give it to Claude Code. """
	request = secrets.token_hex(8)
	answer: Future[bool | None] = Future()
	WAITING[request] = answer
	relay.emit(conversation_id, event | {"request": request})
	try:
		allowed = answer.result(ANSWER_WAIT_S)
	except TimeoutError:
		EXPIRY.expired.emit(request)
		return hooks.permission_decision(allowed=False, reason=UNANSWERED)
	finally:
		WAITING.pop(request, None)
	return hooks.permission_decision(allowed, REFUSED)


def settle(request: str, allowed: bool | None) -> None:
	""" Gives a permission request's hook the user's answer: allowed, refused, or None to leave Claude Code's dialog as it is. """
	if answer := WAITING.pop(request, None):
		with contextlib.suppress(InvalidStateError):
			answer.set_result(allowed)

