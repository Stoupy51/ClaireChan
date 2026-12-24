""" The engine of `remote_control = false`, a headless `claude --print` in stream-json, run on the core's loop by the
`Process` the runners run.

A prompt is one `{"type": "user", ...}` line, `/compact` included. Claude Code queues it behind the turn that runs.
With `--permission-prompt-tool stdio`, a permission is a `control_request` of subtype `can_use_tool`.
It waits for a `control_response`.
"""
# Imports
import logging
import time
from collections.abc import Sequence
from concurrent.futures import Future, wait
from pathlib import Path
from typing import override

import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.app import loop
from clairechan.app.sessions import session
from clairechan.app.sessions.prompt import SYSTEM_PROMPT
from clairechan.claude_code import COMPACTED, hooks, stream
from clairechan.config import Config
from clairechan.conversations.permission import refusal
from clairechan.engines.codex_process import CodexProcess
from clairechan.engines.engine import UNANSWERED, Told
from clairechan.engines.process import Process
from clairechan.hub_protocol import to_hub

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
START_WAIT_S: float = 30.0
""" How long the Qt thread waits for the loop to start a Claude Code. """


# Classes
class HeadlessProcess(Process):
	""" Claude Code as her PC runs it, on the options and in the environment its session gives, recording what its lines hold.
	It starts with its session, and one that died is not started again: the core starts a new session. """

	@override
	async def start(self) -> None:
		await self.launch([*session.COMMAND, *stream.OPTIONS, *self.options], self.variables, errors=True)

	@override
	async def send(self, text: str, images: Sequence[stream.Image] = ()) -> None:
		await self.write(stream.prompt(text, images))

	@override
	def parse(self, line: str) -> list[stream.Event]:
		events = super().parse(line)
		try:
			stream.record(line)
		except Exception:
			LOG.exception("Could not record the fields of a line from Claude Code")
		return events

	@override
	async def on_message(self, message: stream.Event) -> None:
		match message:
			# The hub hears of the session from its hooks, once it knows the conversation
			case stream.Started(session_id, model):
				self.session, self.answering = session_id, model
				await self.report(message)
			# Her face shows the tool's whole input, which the hub's event cuts
			case stream.Asked():
				await super().on_message(message)
				await self.report(message)
			case _:
				await super().on_message(message)


@stp.inheritable
class StreamSession(session.Session):
	""" The default engine: a headless `claude --print` in stream-json, its permission requests asked on its own pipes. """
	intro = SYSTEM_PROMPT
	process: HeadlessProcess | CodexProcess

	@override
	def launch(self, options: list[str], folder: Path, variables: dict[str, str]) -> None:
		self.stopping = False
		""" Whether the running turn was told to stop, which ends it without its Stop hook. """
		self.compacting = False
		""" Whether the next reply ends a manual compaction. """
		if self.account.engine == "codex":
			self.process = CodexProcess(
				self.conversation.id, self.conversation.session, self.account, "pc", loop.tell, str(folder), self.hub_servers,
			)
			self.process.tools_url = self.tools_url
			self.process.denied = list(session.DENIED)
			self.process.instructions = self.prompt.read_text(encoding="utf-8")
		else:
			self.process = HeadlessProcess(
				self.conversation.id, self.conversation.session, self.account, loop.tell, options, variables, str(folder),
			)
		self.process.choice, self.process.permission_wait_s = self.choice, self.permission_wait_s
		self.process.idle = bool(self.conversation.parent)
		if isinstance(self.process, CodexProcess):
			self.started.clear()
			loop.submit(self.process.run_desktop())
			return

		loop.submit(self.process.ensure_started()).result(START_WAIT_S)
		self.started.set()

	@override
	def restart(self, config: Config) -> None:
		# The old Claude Code ends before the new one resumes the same conversation, as it did when it was killed here
		wait([self.close()], loop.CLOSE_WAIT_S)
		self.start(config)

	def on_told(self, told: Told) -> None:
		""" Follows what its Claude Code told on the loop, which the core hands it on the Qt thread. """
		match told:
			case stream.Started(model=model):
				self.model = model
			case to_hub.Reply() if self.compacting:
				self.compacting = False
				told = to_hub.Reply(text=COMPACTED)
			case to_hub.Failed():
				self.compacting = False
			case _:
				pass
		self.happened.emit(self, told)
		if isinstance(told, to_hub.Reply | to_hub.Failed) and self.stopping:
			self.stopping = self.busy = self.taking = False
			self.active_at = time.monotonic()
			self.stopped.emit(self)

	@override
	def on_hook(self, event: hooks.Event) -> None:
		super().on_hook(event)
		if isinstance(event, hooks.PreCompact | hooks.PostCompact) and event.trigger != "auto":
			self.compacting = True

	@override
	def send(self, prompt: str, images: Sequence[stream.Image] = ()) -> None:
		self.taking = True
		if isinstance(self.process, CodexProcess):
			loop.submit(self.process.run_desktop(self.before_prompt(prompt), images))
		else:
			loop.submit(self.process.send(self.before_prompt(prompt), images))

	@override
	def stop(self) -> None:
		if not self.busy:
			return
		self.stopping = True
		loop.submit(self.process.stop())

	@override
	def background(self) -> None:
		loop.submit(self.process.background())

	@override
	def measure(self) -> None:
		loop.submit(self.process.measure())

	@override
	def answer(self, request: str, tool_input: JsonDict, *, allowed: bool | None, answers: dict[str, str] | None = None) -> None:
		reason = UNANSWERED if allowed is None else refusal(tool_input, session.REFUSED)
		loop.submit(self.process.answer(request, allowed=bool(allowed), reason=reason, answers=answers))

	@override
	def close(self) -> Future[None]:
		for file in (self.settings, self.prompt):
			file.unlink(missing_ok=True)
		return loop.submit(self.process.close())

