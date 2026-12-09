""" One conversation's Codex on a runner: `codex app-server` in JSON-RPC over its pipes, its thread resumed by id. """
# Imports
import asyncio
from collections.abc import Sequence

from stouputils.typing import JsonDict

from clairechan.claude_code import environment, stream, usage
from clairechan.codex import protocol
from clairechan.conversations.accounts import Account
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import STOPPED, asked_of, context_of, shortened
from clairechan.runner.engine import PROMPT, Engine, Listener

# Constants
COMMAND: tuple[str, ...] = ("codex", "app-server")
""" What starts Codex, which the tests replace with a script that plays its part. """
HOME_VAR: str = "CODEX_HOME"
""" The environment variable that gives Codex another folder of its own, and so another account. """
ANSWER_WAIT_S: float = 60.0
""" How long a request to Codex may take before the runner gives up on it. """


# Classes
class CodexProcess(Engine[protocol.Message]):
	""" Codex on one conversation and account, started on its first prompt. """
	name = "Codex"

	def __init__(
		self, conversation: str, session: str, account: Account, model: str, machine: str, listener: Listener, cwd: str = "",
	) -> None:
		super().__init__(conversation, session, account, model, machine, listener, cwd)
		self.pending: dict[int, asyncio.Future[protocol.Answered]] = {}
		self.counter = 0
		self.turn = ""
		""" The id of the running turn, which a stop interrupts, empty between turns. """

	async def start(self) -> None:
		variables = environment()
		if self.account.config:
			variables[HOME_VAR] = str(self.account.config)
		await self.launch(COMMAND, variables, errors=False)
		await self.call("initialize", {"clientInfo": protocol.CLIENT, "capabilities": None})
		await self.write(protocol.notification("initialized"))
		await self.open_thread()

	async def open_thread(self) -> None:
		""" Resumes the conversation's thread, or starts one when there is none or Codex has lost it. """
		instructions = PROMPT.format(machine=self.machine)
		self.resumed = False
		if self.session:
			resumed = await self.call("thread/resume", protocol.thread(str(self.cwd), instructions, self.session))
			self.resumed = not resumed.error
		if not self.resumed:
			started = await self.call("thread/start", {**protocol.thread(str(self.cwd), instructions), "model": self.model or None})
			thread: JsonDict = started.result.get("thread") or {}
			if not thread.get("id"):
				raise ConnectionError(f"Codex started no thread: {started.error or started.result}")
			self.session = str(thread["id"])
		await self.listener(to_hub.Session(conversation=self.conversation, session=self.session, account=self.account.name))

	async def call(self, method: str, params: JsonDict) -> protocol.Answered:
		""" Sends a request and waits for its answer. """
		self.counter += 1
		number = self.counter
		answer: asyncio.Future[protocol.Answered] = asyncio.get_running_loop().create_future()
		self.pending[number] = answer
		try:
			await self.write(protocol.request(number, method, params))
			return await asyncio.wait_for(answer, ANSWER_WAIT_S)
		finally:
			self.pending.pop(number, None)

	async def send(self, text: str, images: Sequence[stream.Image] = ()) -> None:
		if self.process is None or self.process.returncode is not None:
			await self.start()
		await self.call("turn/start", protocol.turn(self.session, text, images))

	async def stop(self) -> None:
		""" Interrupts the running turn, without waiting for Codex's answer: the turn then ends as failed. """
		if self.process and self.process.returncode is None and self.turn:
			self.stopping = True
			await self.refuse_all()
			self.counter += 1
			await self.write(protocol.request(self.counter, "turn/interrupt", protocol.interrupt(self.session, self.turn)))

	def verdict(self, request: str, tool_input: dict[str, object], allowed: bool, reason: str) -> str:
		return protocol.answer(int(request), allowed=allowed)

	def parse(self, line: str) -> list[protocol.Message]:
		return protocol.read(line)

	async def on_message(self, message: protocol.Message) -> None:
		conversation = self.conversation
		match message:
			case protocol.Answered(number) if (answer := self.pending.pop(number, None)) and not answer.done():
				answer.set_result(message)
			case protocol.Refused(number):
				await self.write(protocol.answer(number, allowed=False))
			case protocol.Begun(turn):
				self.turn = turn
			case stream.Asked(request, tool, tool_input):
				self.ask(request, tool_input)
				await self.listener(asked_of(conversation, request, tool, tool_input))
			case stream.Limits(used, allowed):
				self.limited = not allowed
				if used or not allowed:
					limits = to_hub.Limits(conversation=conversation, used=used, allowed=allowed, account=self.account.name)
					await self.listener(limits)
			case stream.Said(text):
				await self.listener(to_hub.Said(conversation=conversation, text=text))
			case stream.Used(tool, tool_input):
				await self.listener(to_hub.Tool(conversation=conversation, tool=tool, input=shortened(tool_input)))
			case usage.Measured(breakdown):
				await self.listener(context_of(conversation, breakdown))
			case stream.Finished(failed, text):
				text, self.stopping, self.turn = (STOPPED if self.stopping else text), False, ""
				ended = to_hub.Failed if failed else to_hub.Reply
				await self.listener(ended(conversation=conversation, text=text))
			case _:
				pass

