""" The engine of the remote control mode: one interactive `claude --remote-control` per live conversation, each in a hidden
pseudo-terminal, which Claude's own apps follow and drive. Its permission dialogs are answered by voice through the
`PermissionRequest` hook. """
# Imports
import contextlib
import re
import secrets
import subprocess
import threading
import time
from collections.abc import Sequence
from concurrent.futures import Future, InvalidStateError
from functools import partial
from pathlib import Path
from typing import ClassVar, override

import msgspec
import pyte
import stouputils as stp
from PySide6.QtCore import QObject, QTimer, Signal, SignalInstance
from stouputils.typing import JsonDict
from winpty import PtyProcess

from clairechan.app.sessions import session
from clairechan.app.sessions.prompt import CLAIRE, SESSION_RULES, with_pictures
from clairechan.app.sessions.session import REFUSED, Session
from clairechan.claude_code import PROBE_FLAGS, environment, hooks, stream, terminal, usage
from clairechan.conversations.permission import refusal
from clairechan.conversations.registry import folder_of

# Constants
NAME: str = "ClaireChan"
""" Her sessions' name in the Code list of Claude's apps, followed by the conversation's title when it has one. """
COLUMNS, ROWS = 200, 50
""" The size of the hidden terminal, wide enough that the dialogs Claude Code draws keep their lines whole. """
SUBMIT_WAIT_MS: int = 15_000
""" How long a typed prompt may take to start a turn before the session counts as stuck on something on its screen. """
START_WAIT_MS: int = 60_000
""" How long Claude Code may take to print the session's link before what its hidden screen shows counts as what holds it. """
ANSWER_WAIT_S: float = 60.0
""" How long a permission request posted by a hook waits for the spoken answer. Then Claude Code's own dialog asks it,
which the user answers on claude.ai or on their phone. """
ESCAPE: str = "\x1b"
CONTEXT_WAIT_S: float = 60.0
""" How long the copy of a conversation that tells what fills its context may take, its MCP servers starting first. """
READY_POLL_MS: int = 500
""" How often a prompt sent before Claude Code is ready checks again whether it is. """
WAITING: dict[str, Future[bytes]] = {}
""" The permission requests whose hook waits for the user's answer, by the id `settle` takes. """
INTRO: str = CLAIRE + (
	"ClaireChan started this Claude Code session hidden in a pseudo-terminal, with Remote Control and the auto permission mode, "
	"as one of the user's conversations, which they start, name and switch between by voice. It resumes it each time it starts, "
	"and follows it through hooks to animate your avatar on the screen. "
	"Prompts also come from the Remote Control, on claude.ai or in the Claude app on the user's phone.\n"
) + SESSION_RULES
""" What the app tells the session about itself, before the user's additions from the config. """


# Classes
class Expiry(QObject):
	""" Tells the Qt thread which permission requests their hook left to Claude Code's dialog, the user giving no spoken answer. """
	expired = Signal(str)


EXPIRY: Expiry = Expiry()


@stp.inheritable
class RemoteSession(Session):
	""" Claude Code as the user would run it in a terminal, typed into: Remote Control shows it on their other devices. """
	intro = INTRO
	events = (*hooks.EVENTS, hooks.PERMISSION_REQUEST)
	hook_timeouts: ClassVar[dict[str, float]] = {hooks.PERMISSION_REQUEST: ANSWER_WAIT_S + 10}
	engine_settings: ClassVar[JsonDict] = {"inputNeededNotifEnabled": True}
	""" Remote Control notifies the user's phone when Claude Code waits for them. """
	terminal = True

	@override
	def launch(self, options: list[str], folder: Path, variables: dict[str, str]) -> None:
		self.submitted = 0
		""" How many prompts started a turn. """
		self.requests: set[str] = set()
		""" The permission requests of this session whose hook waits for the user's answer. """
		EXPIRY.expired.connect(self.on_expired)
		self.screen_lock = threading.Lock()
		self.started.clear()
		name = session_name(self.conversation.title)
		argv = [*terminal.UTF8, *session.COMMAND, "--remote-control", name, *options]
		self.pty = PtyProcess.spawn(argv, cwd=str(folder), env=variables, dimensions=(ROWS, COLUMNS))
		self.screen = pyte.Screen(COLUMNS, ROWS)
		""" What the terminal shows, rebuilt from its output: Claude Code only redraws the characters that change. """
		threading.Thread(target=self.read_output, args=(self.pty, self.screen), daemon=True).start()
		QTimer.singleShot(START_WAIT_MS, partial(self.check_started, self.pty))

	def read_output(self, pty: PtyProcess, screen: pyte.Screen) -> None:
		""" Renders the terminal's output, read continuously so the session never blocks on a full pipe,
		then closes the terminal's two sockets once Claude Code ended. """
		output_stream = pyte.Stream(screen)
		resume_answered = False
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
				if not self.started.is_set() and (url := terminal.session_url(shown)):
					self.link = url
					self.started.set()

			# Neither closed by the app nor replaced by the Claude Code a restart started since
			if pty is self.pty and pty is not self.closed:
				self.died.emit(self)
		finally:
			# pywinpty's close() does nothing once isalive() saw the end, which leaves its sockets to the garbage collector
			pty.closed = False
			pty.close(force=True)

	def check_started(self, pty: PtyProcess) -> None:
		if pty is self.pty and pty is not self.closed and not self.started.is_set():
			self.stuck.emit(self, terminal.bottom(self.text()))

	def text(self) -> str:
		with self.screen_lock:
			return "\n".join(self.screen.display)

	@override
	def on_hook(self, event: hooks.Event) -> None:
		super().on_hook(event)
		match event:
			case hooks.UserPromptSubmit():
				self.submitted += 1
			case hooks.PermissionRequest(request=request, tool_name=tool, tool_input=tool_input):
				self.requests.add(request)
				self.asked.emit(self, request, tool, tool_input)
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

	def check_submitted(self, submitted_before: int) -> None:
		if self.submitted == submitted_before:
			self.stuck.emit(self, terminal.bottom(self.text()))

	@override
	def stop(self) -> None:
		""" Presses Escape, which interrupts the running turn without its Stop hook. """
		with self.lock:
			if not self.busy:
				return
			self.busy = self.taking = False
		self.pty.write(ESCAPE)
		self.active_at = time.monotonic()
		self.stopped.emit(self)

	@override
	def measure(self) -> None:
		""" Asks a copy of the conversation with the same options, as the terminal has no pipe to ask on. Claude Code answers it
		from the transcript without a model call, keeps the copy nowhere and leaves the conversation as it was. """
		if self.transcript:
			threading.Thread(target=self.read_context, args=(Path(self.transcript).stem,), daemon=True, name="context").start()

	def read_context(self, session_id: str) -> None:
		copy = ["--resume", session_id, "--fork-session", "--no-session-persistence", *self.options]
		try:
			done = subprocess.run(
				[*session.COMMAND, *stream.OPTIONS, *copy], input=usage.measure(f"context-{time.monotonic_ns()}"),
				cwd=folder_of(self.conversation.cwd), env=environment(self.account.config, self.account.token),
				capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=CONTEXT_WAIT_S, creationflags=PROBE_FLAGS,
				check=False,
			)
		except subprocess.TimeoutExpired:
			return
		breakdowns = [
			event.breakdown for line in done.stdout.splitlines() if "control_response" in line
			for event in stream.read(line) if isinstance(event, usage.Measured)
		]
		for breakdown in breakdowns:
			self.measured.emit(self, breakdown)

	@override
	def answer(self, request: str, tool_input: JsonDict, allowed: bool | None) -> None:
		self.requests.discard(request)
		settle(request, tool_input, allowed)

	def on_expired(self, request: str) -> None:
		if request in self.requests:
			self.requests.discard(request)
			self.expired.emit(self, request)

	@override
	def close(self) -> None:
		with contextlib.suppress(RuntimeError):
			EXPIRY.expired.disconnect(self.on_expired)
		self.closed = self.pty
		super().close()

	@override
	@staticmethod
	def wait(relay: SignalInstance, conversation_id: str, event: hooks.Event) -> bytes | None:
		match event:
			case hooks.PermissionRequest():
				return wait_for_answer(relay, conversation_id, event)
			case _:
				# The other hooks do not wait for the user
				return None

	@override
	def pid(self) -> int:
		# Killed outright: on a clean exit, Remote Control archives the session, which drops it from claude.ai's list
		return self.pty.pid


# Functions
def session_name(title: str) -> str:
	""" The session's name in Claude's apps: `NAME`, then the title, without the characters cmd.exe would read as its own syntax.

	>>> session_name(""), session_name("Météo & 100% (demain)")
	('ClaireChan', 'ClaireChan - Météo 100 demain')
	"""
	cleaned = re.sub(r"\s+", " ", re.sub(r"[^\w '.,-]", "", title)).strip()
	return f"{NAME} - {cleaned}" if cleaned else NAME


def wait_for_answer(relay: SignalInstance, conversation_id: str, event: hooks.PermissionRequest) -> bytes:
	""" Relays a permission request with the id `settle` takes, and waits for the user's spoken answer to give it to Claude Code,
	or leaves the request to Claude Code's own dialog after `ANSWER_WAIT_S`. """
	request = secrets.token_hex(8)
	answer: Future[bytes] = Future()
	WAITING[request] = answer
	relay.emit(conversation_id, msgspec.structs.replace(event, request=request))
	try:
		return answer.result(ANSWER_WAIT_S)
	except TimeoutError:
		EXPIRY.expired.emit(request)
		return hooks.permission_decision(None, "", {})
	finally:
		WAITING.pop(request, None)


def settle(request: str, tool_input: JsonDict, allowed: bool | None) -> None:
	""" Gives a permission request's hook the user's answer: allowed with `tool_input`, refused, or None to leave
	Claude Code's dialog as it is. """
	if answer := WAITING.pop(request, None):
		with contextlib.suppress(InvalidStateError):
			answer.set_result(hooks.permission_decision(allowed, refusal(tool_input, REFUSED), tool_input))

