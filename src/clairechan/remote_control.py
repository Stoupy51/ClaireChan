""" The engine of the remote control mode: one interactive `claude --remote-control` per live conversation, each in a hidden
pseudo-terminal, which Claude's own apps follow and drive. Its permission dialogs are answered by voice through the
`PermissionRequest` hook. """
# Imports
import base64
import contextlib
import math
import re
import secrets
import threading
import time
from collections.abc import Sequence
from concurrent.futures import Future, InvalidStateError
from functools import partial
from pathlib import Path
from typing import ClassVar, override

import pyte
from PySide6.QtCore import QObject, QTimer, Signal, SignalInstance
from stouputils.typing import JsonDict
from winpty import PtyProcess

from clairechan import session
from clairechan.claude_code import PROBE_FLAGS, hooks, panels, stream, terminal, transcripts
from clairechan.config import CAPTURES
from clairechan.session import CLAIRE, REFUSED, SESSION_RULES, Session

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
READY_POLL_MS: int = 500
""" How often a prompt sent before Claude Code is ready checks again whether it is. """
TRANSCRIPT_WAIT_S: float = 10.0
""" How long the end of a turn may take to reach its transcript after its Stop hook, before it is read as it is. """
TRANSCRIPT_POLL_S: float = 0.5
LIMITS_EVERY_S: float = 300.0
""" How long the plan's limits read from `/usage` stay current, each read starting a `claude` for a few seconds. """
LIMITS_READ: dict[str, float] = {}
""" When each account's limits were last read, in `time.monotonic` seconds, by its name. """
WAITING: dict[str, Future[bool | None]] = {}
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
		# chcp 65001: without it the pseudo console feeds Claude Code accented letters in cp850
		argv = ["cmd.exe", "/c", "chcp", "65001", ">nul", "&&", *session.COMMAND, "--remote-control", name, *options]
		self.pty = PtyProcess.spawn(argv, cwd=str(folder), env=variables, dimensions=(ROWS, COLUMNS))
		self.screen = pyte.Screen(COLUMNS, ROWS)
		""" What the terminal shows, rebuilt from its output: Claude Code only redraws the characters that change. """
		threading.Thread(target=self.read_output, args=(self.pty, self.screen), daemon=True).start()
		QTimer.singleShot(START_WAIT_MS, partial(self.check_started, self.pty))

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

	def check_started(self, pty: PtyProcess) -> None:
		if self.alive and pty is self.pty and not self.started.is_set():
			self.stuck.emit(self, terminal.bottom(self.text()))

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
			case "Stop":
				threading.Thread(target=self.report_turn, args=(Path(event["transcript_path"]),), daemon=True).start()
			case _:
				pass

	@override
	def send(self, prompt: str, images: Sequence[stream.Image] = ()) -> None:
		""" Types the prompt, the pictures pasted along saved as files that it names, since a terminal takes text only. """
		if pictures := [save_picture(media_type, data) for media_type, data in images]:
			prompt = f"{prompt} (pictures: {', '.join(str(path) for path in pictures)})".lstrip()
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

	def report_turn(self, transcript: Path) -> None:
		""" Tells what the turn that ended used, read from its transcript, and the plan's limits from `/usage` once they are
		older than `LIMITS_EVERY_S`: what a headless session tells on its own lines. """
		# Claude Code writes the end of the turn, with its duration, only once its Stop hooks answered
		deadline = time.monotonic() + TRANSCRIPT_WAIT_S
		while True:
			spent, self.context, model = stream.spent_in_transcript(transcripts.read_rows(transcript))
			if spent.duration_ms or time.monotonic() > deadline:
				break
			time.sleep(TRANSCRIPT_POLL_S)
		self.model = model or self.model
		self.spent.emit(self, spent)
		# `/usage` reads the account Claude Code signs in with by default
		if self.account.config or time.monotonic() - LIMITS_READ.get(self.account.name, -math.inf) < LIMITS_EVERY_S:
			return
		LIMITS_READ[self.account.name] = time.monotonic()
		if usage := panels.plan_usage(PROBE_FLAGS):
			used = {"five_hour": usage.window.percent / 100, "seven_day": usage.week.percent / 100}
			self.limited.emit(self, used, max(used.values()) < 1)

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
def session_name(title: str) -> str:
	""" The session's name in Claude's apps: `NAME`, then the title, without the characters cmd.exe would read as its own syntax.

	>>> session_name(""), session_name("Météo & 100% (demain)")
	('ClaireChan', 'ClaireChan - Météo 100 demain')
	"""
	cleaned = re.sub(r"\s+", " ", re.sub(r"[^\w '.,-]", "", title)).strip()
	return f"{NAME} - {cleaned}" if cleaned else NAME


def save_picture(media_type: str, data: str) -> Path:
	""" Writes a picture sent with a prompt in `CAPTURES`, a folder the session reads without asking. """
	path = CAPTURES / f"pasted-{time.time_ns()}.{media_type.rpartition('/')[2]}"
	path.write_bytes(base64.b64decode(data))
	return path


def wait_for_answer(relay: SignalInstance, conversation_id: str, event: JsonDict) -> bytes:
	""" Relays a permission request with the id `settle` takes, and waits for the user's spoken answer to give it to Claude Code,
	or leaves the request to Claude Code's own dialog after `ANSWER_WAIT_S`. """
	request = secrets.token_hex(8)
	answer: Future[bool | None] = Future()
	WAITING[request] = answer
	relay.emit(conversation_id, event | {"request": request})
	try:
		allowed = answer.result(ANSWER_WAIT_S)
	except TimeoutError:
		EXPIRY.expired.emit(request)
		return hooks.permission_decision(None, "")
	finally:
		WAITING.pop(request, None)
	return hooks.permission_decision(allowed, REFUSED)


def settle(request: str, allowed: bool | None) -> None:
	""" Gives a permission request's hook the user's answer: allowed, refused, or None to leave Claude Code's dialog as it is. """
	if answer := WAITING.pop(request, None):
		with contextlib.suppress(InvalidStateError):
			answer.set_result(allowed)

