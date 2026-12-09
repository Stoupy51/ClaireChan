""" One conversation's Claude Code on a runner: `claude --print` in stream-json, without the windows, hooks and tools of her PC. """
# Imports
import asyncio
import uuid
from collections.abc import Sequence

from clairechan.claude_code import effort, environment, instructions, stream, transcripts, usage
from clairechan.conversations.accounts import Account
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import STOPPED, asked_of, branch_of, context_of, outcome_of, place_of, shortened, usage_of
from clairechan.runner.engine import PROMPT, Engine, Listener

# Constants
COMMAND: tuple[str, ...] = ("claude",)
""" What starts Claude Code, which the tests replace with a script that plays its part. """


# Classes
class Process(Engine[stream.Event]):
	""" Claude Code on one conversation and account, started on its first prompt. """
	name = "Claude Code"

	def __init__(
		self, conversation: str, session: str, account: Account, model: str, machine: str, listener: Listener, cwd: str = "",
	) -> None:
		super().__init__(conversation, session, account, model, machine, listener, cwd)
		self.answering = ""
		""" The full id of the model Claude Code answers with, known once it started. """
		self.context = 0
		""" The tokens the model read for its last step. """

	async def start(self) -> None:
		self.resumed = bool(self.session and transcripts.sessions(self.session, self.account.projects))
		if self.resumed:
			pick = ["--resume", self.session]
		else:
			# A conversation that comes back to this machine after another one held it starts a session of a new id
			fresh = not transcripts.sessions(self.conversation, self.account.projects)
			pick = ["--session-id", self.conversation if fresh else str(uuid.uuid4())]
		argv = [
			*COMMAND, *stream.OPTIONS, "--permission-mode", "auto", *self.choice.options(self.model),
			"--append-system-prompt", f"{PROMPT.format(machine=self.machine)}\n{instructions()}".strip(), *pick,
		]
		await self.launch(argv, environment(self.account.config, self.account.token), errors=True)

	async def send(self, text: str, images: Sequence[stream.Image] = ()) -> None:
		if self.process is None or self.process.returncode is not None:
			await self.start()
		await self.write(stream.prompt(text, images))

	async def stop(self) -> None:
		if self.process and self.process.returncode is None:
			self.stopping = True
			await self.refuse_all()
			await self.write(stream.interrupt(f"stop-{uuid.uuid4()}"))

	async def measure(self) -> None:
		if self.process and self.process.returncode is None:
			await self.write(usage.measure(f"context-{uuid.uuid4()}"))

	def verdict(self, request: str, tool_input: dict[str, object], allowed: bool, reason: str) -> str:
		return stream.answer(request, tool_input, allowed=allowed, reason=reason)

	def parse(self, line: str) -> list[stream.Event]:
		return stream.read(line)

	async def on_message(self, message: stream.Event) -> None:
		conversation = self.conversation
		match message:
			case stream.Started(session, model):
				self.session, self.answering = session, model
				await self.listener(to_hub.Session(conversation=conversation, session=session, account=self.account.name))
			case stream.Asked(request, tool, tool_input):
				self.ask(request, tool_input)
				await self.listener(asked_of(conversation, request, tool, tool_input))
			case stream.Limits(used, allowed):
				self.limited = not allowed
				await self.listener(to_hub.Limits(conversation=conversation, used=used, allowed=allowed, account=self.account.name))
			case stream.Said(text):
				await self.listener(to_hub.Said(conversation=conversation, text=text))
			case stream.Used(tool, tool_input, use):
				await self.listener(to_hub.Tool(conversation=conversation, tool=tool, input=shortened(tool_input), use=use))
			case stream.Result() as result:
				await self.listener(outcome_of(conversation, result))
			case stream.Context(tokens):
				self.context = tokens
			case usage.Spent() as spent:
				await self.listener(usage_of(conversation, spent, self.context, self.answering, self.account.name))
			case usage.Measured(breakdown):
				await self.listener(context_of(conversation, breakdown))
			case stream.Finished(failed, text):
				text, self.stopping = (STOPPED if self.stopping else text), False
				branch = await asyncio.to_thread(branch_of, self.cwd)
				level = self.choice.effort or effort(self.account.config)
				await self.listener(place_of(conversation, self.cwd, branch, self.answering, level))
				ended = to_hub.Failed if failed else to_hub.Reply
				await self.listener(ended(conversation=conversation, text=text))
				await self.measure()

