""" The engine of `remote_control = false`, a headless `claude --print` in stream-json.

A prompt is one `{"type": "user", ...}` line, `/compact` included. Claude Code queues it behind the turn that runs.
With `--permission-prompt-tool stdio`, a permission is a `control_request` of subtype `can_use_tool`.
It waits for a `control_response`.
"""
# Imports
import logging
import queue
import subprocess
import threading
import time
from collections.abc import Sequence
from pathlib import Path
from typing import override

import stouputils as stp
from PySide6.QtCore import Qt, Signal
from stouputils.typing import JsonDict

from clairechan.app.sessions import session
from clairechan.app.sessions.prompt import SYSTEM_PROMPT
from clairechan.claude_code import stream, usage
from clairechan.conversations.permission import refusal
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import context_of, usage_of

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
UNANSWERED: str = "The user did not answer."


# Classes
@stp.inheritable
class StreamSession(session.Session):
	""" The default engine: a headless `claude --print` in stream-json, its permission requests asked on its own pipes. """
	intro = SYSTEM_PROMPT
	lines = Signal(object)
	""" What one line the session wrote tells (`stream.Event`s), read on the thread that reads its output. """
	ended = Signal(object)
	""" A Claude Code process ended, seen by the thread that read its output. """

	@override
	def launch(self, options: list[str], folder: Path, variables: dict[str, str]) -> None:
		self.stopping = False
		""" Whether the running turn was told to stop, which ends it without its Stop hook. """
		# The reader threads only post to these, which run on the Qt thread: connected before one starts, and once
		self.lines.connect(self.on_lines, Qt.ConnectionType.UniqueConnection)
		self.ended.connect(self.on_ended, Qt.ConnectionType.UniqueConnection)
		self.process = subprocess.Popen(
			[*session.COMMAND, *stream.OPTIONS, *options], cwd=folder, env=variables,
			stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
			text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
		)
		self.inbox: queue.Queue[str | None] = queue.Queue()
		""" The lines for Claude Code to read, written on a thread of their own, so a stuck session never freezes Qt. None ends it. """
		threading.Thread(target=write_input, args=(self.process, self.inbox), daemon=True).start()
		threading.Thread(target=self.read_output, args=(self.process,), daemon=True).start()
		threading.Thread(target=log_errors, args=(self.process, self.conversation.id), daemon=True).start()
		self.started.set()

	def read_output(self, process: subprocess.Popen[str]) -> None:
		""" Reads what the session writes, continuously so that it never blocks on a full pipe, and posts it to the Qt thread,
		which owns the session: this thread writes nothing of it. It then waits for the process's end. """
		assert process.stdout
		try:
			with process.stdout:
				for line in process.stdout:
					if events := read_line(line):
						self.lines.emit(events)
		finally:
			self.ended.emit(process)
			process.wait()

	def on_lines(self, events: list[stream.Event]) -> None:
		""" Follows what one line of the session tells the app. """
		for event in events:
			match event:
				case stream.Started(_session, model):
					self.model = model
					self.happened.emit(self, event)
				case stream.Asked():
					self.ask(event)
				case stream.Limits(used, allowed):
					self.happened.emit(self, to_hub.Limits(used=used, allowed=allowed, account=self.account.name))
				case stream.Context(tokens):
					self.context = tokens
				case usage.Spent():
					self.happened.emit(self, usage_of(event, self.context, self.model, self.account.name))
				case usage.Measured(breakdown):
					self.happened.emit(self, context_of(breakdown))
				case stream.Finished():
					self.on_finished()
				case _:
					pass

	def on_ended(self, process: subprocess.Popen[str]) -> None:
		""" A death, unless the app closed that Claude Code or the one a restart started since replaced it. """
		if process is self.process and process is not self.closed:
			self.happened.emit(self, to_hub.Died())

	def on_finished(self) -> None:
		""" A turn ended: the one told to stop, which has no Stop hook, ends here. """
		stopped, self.stopping = self.stopping, False
		if stopped:
			self.busy = self.taking = False
			self.active_at = time.monotonic()
			self.stopped.emit(self)

	@override
	def send(self, prompt: str, images: Sequence[stream.Image] = ()) -> None:
		self.taking = True
		self.inbox.put(stream.prompt(self.before_prompt(prompt), images))

	@override
	def stop(self) -> None:
		if not self.busy:
			return
		self.stopping = True
		self.inbox.put(stream.interrupt(f"stop-{time.monotonic_ns()}"))

	@override
	def measure(self) -> None:
		self.inbox.put(usage.measure(f"context-{time.monotonic_ns()}"))

	@override
	def answer(self, request: str, tool_input: JsonDict, allowed: bool | None) -> None:
		self.stop_waiting(request)
		reason = refusal(tool_input, session.REFUSED) if allowed is False else UNANSWERED
		self.inbox.put(stream.answer(request, tool_input, allowed=bool(allowed), reason=reason))

	@override
	def close(self) -> None:
		self.inbox.put(None)
		self.closed = self.process
		super().close()

	@override
	def pid(self) -> int:
		return self.process.pid


# Functions
def read_line(line: str) -> list[stream.Event]:
	""" What a line of the session tells the app. A line it cannot read, whatever its shape, is logged and gives nothing. """
	try:
		events = stream.read(line)
	except Exception:
		LOG.warning("Unreadable line from Claude Code: %s", line[:300])
		return []
	try:
		stream.record(line)
	except Exception:
		LOG.exception("Could not record the fields of a line from Claude Code")
	return events


def write_input(process: subprocess.Popen[str], inbox: queue.Queue[str | None]) -> None:
	""" Writes the lines of `inbox` to Claude Code as it reads them, until a None or until it stops reading, then closes its input. """
	assert process.stdin
	try:
		with process.stdin:
			while (line := inbox.get()) is not None:
				process.stdin.write(line)
				process.stdin.flush()
	except OSError:
		LOG.warning("Claude Code no longer reads its input")


def log_errors(process: subprocess.Popen[str], conversation_id: str) -> None:
	""" Writes in the log what Claude Code prints on its error output, which it would block on if nobody read it. """
	assert process.stderr
	with process.stderr:
		for line in process.stderr:
			if line.strip():
				LOG.warning("Claude Code (%s): %s", conversation_id[:8], line.rstrip())

