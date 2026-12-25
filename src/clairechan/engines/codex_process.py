""" One conversation's Codex on a runner: `codex app-server` in JSON-RPC over its pipes, its thread resumed by id. """
# Imports
import asyncio
import shutil
import time
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path

from stouputils.typing import JsonDict

from clairechan.claude_code import COMPACTED, catalog, environment, is_claude, stream, usage
from clairechan.codex import protocol, rollout, settings
from clairechan.conversations.accounts import Account, Pool
from clairechan.engines.engine import PROMPT, Engine, Listener, Told
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import STOPPED, asked_of, context_of, place_of

# Constants
COMMAND: tuple[str, ...] = ("codex", "app-server")
""" What starts Codex, which the tests replace with a script that plays its part. """
HOME_VAR: str = "CODEX_HOME"
""" The environment variable that gives Codex another folder of its own, and so another account. """
CALL_WAIT_S: float = 60.0
""" How long a request to Codex may take before the runner gives up on it. """
PROBE_WAIT_S: float = 15.0
""" How long a `codex app-server` started for one request, with no conversation, has to answer. """


# Classes
class CodexProcess(Engine[protocol.Message]):
	""" Codex on one conversation and account. """
	name = "Codex"

	def __init__(
		self, conversation: str, session: str, account: Account, machine: str, listener: Listener[protocol.Message], cwd: str = "",
		hub_servers: dict[str, dict[str, str]] | None = None,
	) -> None:
		super().__init__(conversation, session, account, listener, cwd)
		self.machine = machine
		self.hub_servers = hub_servers or {}
		""" The hub's MCP servers this machine relays, as `Relay.servers` gives them. """
		self.pending: dict[int, asyncio.Future[protocol.Answered]] = {}
		self.counter = 0
		self.model = self.effort = self.tools_url = self.instructions = ""
		self.denied: list[str] = []
		self.context = self.window = 0
		self.responses: dict[str, protocol.Tokens] = {}
		self.estimates: list[protocol.Tokens] = []
		self.began = 0.0
		self.compacting = False
		self.rollout: Path | None = None
		self.offset: int | None = None
		self.turn = ""
		""" The id of the running turn, which a stop interrupts, empty between turns. """
		self.full_until = 0
		""" When the fullest window of the account's limits resets, in Unix seconds, as Codex last told it. """

	async def start(self) -> None:
		await self.initialize()
		await self.open_thread()

	async def initialize(self) -> None:
		# Each Python a thread runs reserves some 30 MB per core for numpy otherwise
		variables = environment(folder=self.cwd) | {"OPENBLAS_NUM_THREADS": "1"}
		if self.account.config:
			variables[HOME_VAR] = str(self.account.config)
		# On Windows npm installs codex.cmd, which a bare name does not reach
		program, *arguments = COMMAND
		await self.launch([shutil.which(program) or program, *arguments], variables, errors=False)
		await self.call("initialize", {"clientInfo": protocol.CLIENT, "capabilities": None})
		await self.write(protocol.notification("initialized"))

	def parameters(self) -> dict[str, object]:
		""" Settings of a new or resumed thread, keeping credentials local to its account. """
		home = self.account.config or Path.home() / ".codex"
		ours: dict[str, settings.Server] = {
			name: {"url": server["url"], "default_tools_approval_mode": "approve"} for name, server in self.hub_servers.items()
		}
		if self.tools_url:
			ours["clairechan"] = {"url": self.tools_url}

		config = settings.overrides(home, ours, self.denied)
		if self.choice.effort:
			config["model_reasoning_effort"] = self.choice.effort
		if self.choice.autocompact:
			config["model_auto_compact_token_limit"] = self.choice.autocompact

		reviewer = self.choice.reviewer or self.account.reviewer
		prompt = PROMPT.format(machine=self.machine) + settings.guidance(home, self.cwd, self.instructions)
		params = protocol.thread(str(self.cwd), prompt, reviewer=reviewer)
		if config:
			params["config"] = config
		if self.choice.model and not is_claude(self.choice.model):
			params["model"] = self.choice.model
		return params

	async def open_thread(self) -> None:
		""" Only a missing thread starts a new conversation. A locked one must not fork silently. """
		params = await asyncio.to_thread(self.parameters)
		response = await self.call("thread/resume", params | {"threadId": self.session}) if self.session else None
		self.resumed = bool(response and not response.error)
		if not response or response.error:
			if response and not missing_thread(response.error):
				raise ConnectionError(response.error)
			response = await self.call("thread/start", params)
			thread: JsonDict = response.result.get("thread") or {}
			if not thread.get("id"):
				raise ConnectionError(response.error or "Codex returned no thread")
			self.session = str(thread["id"])

		path = response.result["thread"].get("path")
		self.rollout = Path(path) if path else None
		self.model = str(response.result.get("model") or params.get("model") or "")
		self.effort = str(response.result.get("reasoningEffort") or self.choice.effort or "")
		if self.model:
			await self.identify()
		await self.report(to_hub.Session(session=self.session, account=self.account.name))

	async def identify(self) -> None:
		""" Attach the server's actual selection to this thread, including after a model change. """
		identity = f"Codex reports your current exact model ID as {self.model}. Give that ID when asked your model or version."
		if self.tools_url:
			identity += (
				" After each final reply, append a separate <spoken-ja>...</spoken-ja> line for desktop speech."
				" Inside, summarize your reply in natural Japanese with kana, at most 80 characters, no links or code."
			)
		if self.effort:
			identity += f" Your current reasoning effort is {self.effort}."
		await self.call("thread/inject_items", protocol.identity(self.session, identity))
		await self.report(place_of(self.cwd, "", self.model, self.effort))

	async def call(self, method: str, params: JsonDict) -> protocol.Answered:
		""" Sends a request and waits for its answer. """
		self.counter += 1
		number = self.counter
		answer: asyncio.Future[protocol.Answered] = asyncio.get_running_loop().create_future()
		self.pending[number] = answer
		try:
			await self.write(protocol.request(number, method, params))
			return await asyncio.wait_for(answer, CALL_WAIT_S)
		finally:
			self.pending.pop(number, None)

	async def run_desktop(self, text: str | None = None, images: Sequence[stream.Image] = ()) -> None:
		try:
			if text is None:
				await self.ensure_started()
				return

			await self.report(to_hub.Prompt(text=text))
			await self.send(text, images)
		except (OSError, ValueError, TimeoutError) as error:
			if not self.closed:
				await self.report(to_hub.Failed(text=str(error) or "Codex timed out"))
				await self.close()
				await self.listener(self, to_hub.Died())

	async def send(self, text: str, images: Sequence[stream.Image] = ()) -> None:
		self.stopping = False
		await self.ensure_started()
		if self.rollout and self.offset is None:
			self.offset, _ = await asyncio.to_thread(rollout.activity, self.rollout, None, "")
		self.compacting = text == "/compact"
		if self.compacting:
			answer = await self.call("thread/compact/start", {"threadId": self.session})
		else:
			answer = await self.call("turn/start", protocol.turn(self.session, text, images))
		if answer.error:
			await self.on_message(stream.Finished(failed=True, text=answer.error))

	async def usage_report(self, name: str) -> str:
		if name == "context":
			if not self.window:
				return f"{self.model}: no context measurement yet."
			return f"{self.model}: {self.context} / {self.window} tokens ({self.context / self.window:.1%})"

		limits = await self.read_limits()
		await self.on_message(limits)
		lines = [f"ChatGPT ({self.account.name})"]
		for period, share in limits.used.items():
			reset = datetime.fromtimestamp(at).astimezone().isoformat() if (at := limits.resets.get(period)) else ""
			lines.append(f"{period}: {share:.0%}" + (f", resets {reset}" if reset else ""))
		return "\n".join(lines) if limits.used else "No ChatGPT limits reported for this account."

	async def read_limits(self) -> stream.Limits:
		answer = await self.call("account/rateLimits/read", {})
		if answer.error:
			raise ValueError(answer.error)
		return protocol.limits(answer.result["rateLimits"])

	async def stop(self) -> None:
		""" Interrupts the running turn, without waiting for Codex's answer: the turn then ends as failed. """
		self.stopping = True
		if self.process and self.process.returncode is None and self.turn:
			await self.refuse_all()
			self.counter += 1
			await self.write(protocol.request(self.counter, "turn/interrupt", protocol.interrupt(self.session, self.turn)))

	def verdict(self, request: str, tool_input: dict[str, object], *, allowed: bool, reason: str) -> str:
		if "questions" in tool_input:
			return protocol.answers(int(request), tool_input, allowed=allowed)
		return protocol.answer(int(request), allowed=allowed)

	def parse(self, line: str) -> list[protocol.Message]:
		return protocol.read(line)

	async def on_message(self, message: protocol.Message) -> None:
		if self.rollout and self.turn and isinstance(message, (to_hub.Tool, protocol.Tokens, stream.Finished)):
			self.offset, items = await asyncio.to_thread(rollout.activity, self.rollout, self.offset, self.turn)
			for item in items:
				if isinstance(item, protocol.Tokens):
					self.responses[item.response] = item
				else:
					await self.report(to_hub.Tool(tool="exec", input={"command": item}))

		match message:
			case protocol.Answered(number) if (answer := self.pending.pop(number, None)) and not answer.done():
				answer.set_result(message)
			case protocol.Refused(number):
				await self.write(protocol.answer(number, allowed=False))
			case protocol.Begun(turn):
				self.turn = turn
				self.began = time.monotonic()
				if self.stopping:
					await self.stop()
			case stream.Asked(request, tool, tool_input):
				self.ask(request, tool_input)
				await self.report(asked_of(request, tool, tool_input))
				await self.report(message)
			case stream.Limits(used, allowed, resets):
				self.limited = not allowed
				self.full_until = resets.get(max(used, key=used.__getitem__, default=""), self.full_until)
				if used or not allowed:
					await self.report(to_hub.Limits(used=used, allowed=allowed, account=self.account.name, resets=resets))
			case stream.Said(text):
				await self.report(to_hub.Said(text=text))
			case to_hub.Tool() | to_hub.Live():
				await self.report(message)
			case usage.Measured(breakdown):
				self.context = int(breakdown["used"])
				self.window = int(breakdown["window"])
				await self.report(context_of({**breakdown, "model": self.model}))
			case protocol.Tokens() if self.turn:
				self.estimates.append(message)
			case stream.Finished(failed, text):
				await self.finish_turn(failed=failed, text=text)
			case _:
				pass

	async def finish_turn(self, *, failed: bool, text: str) -> None:
		text, self.stopping, self.turn = (STOPPED if self.stopping else text), False, ""
		steps = self.responses.values() or self.estimates
		if steps:
			await self.report(to_hub.Usage(
				input=sum(step.read - step.cached for step in steps), cache_read=sum(step.cached for step in steps),
				output=sum(step.written for step in steps), context=self.context, steps=len(steps),
				model=self.model, account=self.account.name, duration_ms=int((time.monotonic() - self.began) * 1000),
			))
			self.responses.clear()
			self.estimates.clear()
		if self.compacting and not failed:
			text = COMPACTED
		self.compacting = False
		retry_at = self.full_until if self.limited else 0
		await self.report(to_hub.Failed(text=text, retry_at=retry_at) if failed else to_hub.Reply(text=text))


# Functions
async def ignore(_agent: Engine[protocol.Message], _event: Told) -> None:
	""" The listener of a `CodexProcess` that only answers a request, whose conversation nobody follows. """


async def plan_limits(account: Account) -> to_hub.Limits | None:
	""" What a Codex account used of its plan's limits, asked of a `codex app-server` started for it alone.
	None when it did not answer within `PROBE_WAIT_S`. """
	probe = CodexProcess("limits", "", account, "", ignore)
	try:
		async with asyncio.timeout(PROBE_WAIT_S):
			await probe.initialize()
			limits = await probe.read_limits()
	except (TimeoutError, OSError, ValueError):
		return None
	finally:
		await probe.close()
	return to_hub.Limits(used=limits.used, allowed=limits.allowed, account=account.name, resets=limits.resets)


def missing_thread(error: str) -> bool:
	return "no rollout" in error.lower() or "not found" in error.lower()


def account_list(pool: Pool) -> to_hub.Accounts:
	return to_hub.Accounts(
		names=[account.name for account in pool.accounts],
		labels={account.name: label for account in pool.accounts if (label := account.plan_label)},
		models=pool.catalogs,
		versions=catalog.versions(),
	)

