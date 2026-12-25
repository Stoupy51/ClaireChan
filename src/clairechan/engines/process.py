""" One conversation's Claude Code on a runner: `claude --print` in stream-json, without the windows, hooks and tools of her PC. """
# Imports
import asyncio
import uuid
from collections.abc import Sequence
from datetime import datetime

from clairechan.claude_code import effort, panels, peers, resume, stream, usage
from clairechan.claude_code.thinking import Thought
from clairechan.conversations.accounts import Account
from clairechan.engines.engine import Engine, Listener
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import STOPPED, asked_of, branch_of, context_of, outcome_of, place_of, tool_of, usage_of

# Constants
COMMAND: tuple[str, ...] = ("claude",)
""" What starts Claude Code, which the tests replace with a script that plays its part. """


# Classes
class Process(Engine[stream.Event]):
	""" Claude Code on one conversation and account, started on its first prompt. """
	name = "Claude Code"

	def __init__(
		self, conversation: str, session: str, account: Account, listener: Listener[stream.Event], options: Sequence[str],
		variables: dict[str, str], cwd: str = "",
	) -> None:
		super().__init__(conversation, session, account, listener, cwd)
		self.options, self.variables = options, variables
		""" What the host starts Claude Code with, besides what makes it a stream-json session and the conversation it resumes:
		its options, and its environment. """
		self.answering = ""
		""" The full id of the model Claude Code answers with, known once it started. """
		self.context = 0
		""" The tokens the model read for its last step. """

	async def start(self) -> None:
		pick = resume.pick(self.session, self.conversation, self.account.projects)
		self.resumed = pick[0] == "--resume"
		await self.launch([*COMMAND, *stream.OPTIONS, peers.REPLAY, *self.options, *pick], self.variables, errors=True)

	async def send(self, text: str, images: Sequence[stream.Image] = ()) -> None:
		await self.ensure_started()
		await self.write(stream.prompt(text, images))

	async def stop(self) -> None:
		if self.process and self.process.returncode is None:
			self.stopping = True
			await self.refuse_all()
			await self.write(stream.control(f"stop-{uuid.uuid4()}", "interrupt"))

	async def background(self) -> None:
		if self.process and self.process.returncode is None:
			await self.write(stream.control(f"background-{uuid.uuid4()}", "background_tasks"))

	async def measure(self) -> None:
		if self.process and self.process.returncode is None:
			await self.write(usage.measure(f"context-{uuid.uuid4()}"))

	def verdict(self, request: str, tool_input: dict[str, object], *, allowed: bool, reason: str) -> str:
		return stream.answer(request, tool_input, allowed=allowed, reason=reason)

	def parse(self, line: str) -> list[stream.Event]:
		return stream.read(line)

	async def on_message(self, message: stream.Event) -> None:
		match message:
			case stream.Started(session, model):
				self.session, self.answering = session, model
				await self.report(to_hub.Session(session=session, account=self.account.name))
			case stream.Asked(request, tool, tool_input):
				self.ask(request, tool_input)
				await self.report(asked_of(request, tool, tool_input))
			case stream.Limits(used, allowed, resets):
				self.limited = not allowed
				await self.report(to_hub.Limits(used=used, allowed=allowed, account=self.account.name, resets=resets))
			case peers.Written(text):
				await self.report(to_hub.Prompt(text=text))
			case stream.Said(text):
				await self.report(to_hub.Said(text=text))
			case Thought(text):
				await self.report(to_hub.Thought(text=text))
			case stream.Used(tool, tool_input, use):
				await self.report(tool_of(tool, tool_input, use))
			case stream.Result() as result:
				await self.report(outcome_of(result))
			case stream.Context(tokens):
				self.context = tokens
			case usage.Spent() as spent:
				await self.report(usage_of(spent, self.context, self.answering, self.account.name))
			case usage.Measured(breakdown):
				await self.report(context_of(breakdown))
			case stream.Finished(failed, text):
				text, self.stopping = (STOPPED if self.stopping else text), False
				branch = await asyncio.to_thread(branch_of, self.cwd)
				level = self.choice.effort or effort(self.answering, self.account.config)
				await self.report(place_of(self.cwd, branch, self.answering, level))
				retry_at = panels.limit_reset(text, datetime.now()) if failed else 0
				await self.report(to_hub.Failed(text=text, retry_at=retry_at) if failed else to_hub.Reply(text=text))
				await self.measure()

