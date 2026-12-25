""" `clairechan-runner`: connects this machine to the hub, runs the conversations it gives, and tells it what they do.
Its token, from `clairechan-hub pair <machine> --role runner`, is read from `CLAIRECHAN_TOKEN` or `runner.token` in `APP_DATA`. """
# Imports
import asyncio
import concurrent.futures
import logging
from pathlib import Path
from typing import Any, assert_never

from websockets.exceptions import WebSocketException

from clairechan.claude_code import Choice, environment, instructions, stream, transcripts
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.copies import Copies, Rules
from clairechan.conversations.disk import lower_priority
from clairechan.conversations.permission import ACTING_TOOLS
from clairechan.engines.codex_process import CodexProcess, account_list
from clairechan.engines.engine import PROMPT, Engine, Told
from clairechan.engines.process import Process
from clairechan.engines.sign_in import SignIns
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import Socket, images_of
from clairechan.hub_protocol.copier import Copier
from clairechan.hub_protocol.mcp_relay import Relay
from clairechan.hub_protocol.shell_tasks import Pulse
from clairechan.paths import APP_DATA
from clairechan.runner import carried, shell_tasks, sisters

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
UNSENT: int = 1000
""" The most events kept while the hub is out of reach, sent once it is back: the oldest go first beyond. """
SEND_WAIT_S: float = 60.0
type Agent = Engine[Any]  # either engine, whose listener takes its own kind of messages


# Classes
class Runner:
	""" The conversations this machine runs, and the accounts they run on, of either engine. """

	def __init__(
		self, machine: str, model: str, pool: Pool, rules: Rules | None = None, carried: Path = APP_DATA / "carried",
		permission_wait_s: float = 0,
	) -> None:
		self.machine, self.model, self.pool, self.permission_wait_s = machine, model, pool, permission_wait_s
		self.processes: dict[str, Agent] = {}
		self.picked: dict[str, str] = {}
		""" The account the user picked for each conversation, by its id, until that account refuses a turn. """
		self.socket: Socket | None = None
		self.told: set[str] = set()
		""" The conversations whose session here already knows their history. """
		self.unsent: list[str] = []
		""" The events told while the hub was out of reach, in order. """
		self.sign_ins = SignIns()
		self.copier = Copier(rules or Rules())
		self.carried = Copies(carried)
		self.known: dict[str, to_runner.Listed] = {}
		""" The hub's conversations, by their id, as it last listed them. """
		self.copying: set[str] = set()
		""" The conversations whose copy is being brought up to date. """
		self.loop: asyncio.AbstractEventLoop | None = None
		self.relay = Relay(self, kept="runner")
		self.pulse = Pulse()
		self.telling: set[asyncio.Future[None]] = set()
		""" What tells the hub how far the turns are and the sister sessions, kept until done. """

	async def connected(self) -> None:
		""" Sends the hub what it missed while it was out of reach. """
		self.loop = asyncio.get_running_loop()
		self.copier.lost()
		unsent, self.unsent = self.unsent, []
		for line in unsent:
			await self.deliver(line)
		await self.deliver(to_hub.ENCODER.encode(account_list(self.pool)).decode())

	async def send(self, message: to_hub.Frame) -> None:
		""" Sends the hub what is worth nothing once it is late, dropped while the hub is out of reach. """
		if self.socket:
			await self.socket.send(to_hub.ENCODER.encode(message).decode())

	async def deliver(self, line: str) -> None:
		""" Sends the hub a line, or keeps it for when the hub is back, so that the agent's events are read on meanwhile. """
		if self.socket and not self.unsent:
			try:
				await self.socket.send(line)
				return
			except (OSError, WebSocketException) as error:
				LOG.warning("Hub lost while telling it an event (%s)", error)
		self.unsent = [*self.unsent, line][-UNSENT:]

	async def handle(self, message: to_runner.Message) -> None:
		""" Carries out what the hub asks. """
		match message:
			case to_runner.Held():
				self.copier.on_held(message)
				self.copy_all()
				sisters.start(self, message.steps)
			case to_runner.Copied():
				self.copier.on_copied(message)
			case to_runner.Prompt(conversation=conversation, text=to_runner.CLEAR):
				await self.forget(conversation)
			case to_runner.Prompt():
				await self.prompt(message)
			case to_runner.Verdict(conversation=conversation) if process := self.processes.get(conversation):
				await process.answer(message.request, allowed=message.allowed, answers=message.answers)
			case to_runner.Stop(conversation=conversation) if process := self.processes.get(conversation):
				await process.stop()
			case to_runner.Background(conversation=conversation) if process := self.processes.get(conversation):
				await process.background()
			case to_runner.Context(conversation=conversation) if process := self.processes.get(conversation):
				await process.measure()
			case to_runner.Forget(conversation=conversation):
				await self.forget(conversation)
			case to_runner.Conversations(conversations=entries):
				self.known = {entry.id: entry for entry in entries}
			case to_runner.Conversation():
				self.known[message.id] = message
			case to_runner.Deleted(conversation=conversation):
				self.known.pop(conversation, None)
			case to_runner.CopyWanted(conversation=conversation):
				self.copy_soon(conversation)
			case to_runner.Carry():
				await asyncio.to_thread(self.carried.write, self.machine, message)
			case to_runner.Carried():
				await carried.take(self, message)
			case to_runner.SignIn():
				await self.sign_ins.handle(message, self.pool, self.send)
			case to_runner.Prefer(account=account):
				self.pool.preferred = account
			case to_runner.McpAnswer():
				self.relay.answered(message)
			case to_runner.Tasks():
				await shell_tasks.answer(self, message)
			case to_runner.Model(conversation=conversation, account=account) if account and not sisters.held(self, conversation):
				self.pool.pick(account, conversation)
				self.picked[conversation] = account
				# Held on the account it runs on, its session already knows what was said
				if not (live := self.processes.get(conversation)) or live.account.name != account:
					self.told.discard(conversation)
			case to_runner.Promote() | to_runner.Stop() | to_runner.Model() | to_runner.ChildPrompt() | to_runner.Background():
				sisters.ask(self, message)
			case (
				to_runner.Rename() | to_runner.Focus() | to_runner.Unqueue() | to_runner.Context() | to_runner.Uncopy()
				| to_runner.Verdict() | to_runner.Copy() | to_runner.MatrixSet() | to_runner.Locate() | to_runner.Reveal()
				| to_runner.Limits() | to_runner.McpCall() | to_runner.Video() | to_runner.Transcribe()
			):
				pass  # Asked of a conversation this runner has no agent for, or of the PC's app only
			case _:
				assert_never(message)

	async def forget(self, conversation: str) -> None:
		""" Drops what this runner keeps of a conversation, and stops its agent. """
		self.told.discard(conversation)
		self.picked.pop(conversation, None)
		if process := self.processes.pop(conversation, None):
			await process.close()

	async def prompt(self, message: to_runner.Prompt) -> None:
		""" Sends a prompt, after the history of the conversation when its session here is a new one. """
		conversation, text = message.conversation, message.text
		choice = Choice.offered(message.model, message.effort, message.reviewer, message.autocompact)
		if message.account_picked and self.pool.refused.get(conversation) != message.account:
			self.picked[conversation] = message.account
		elif self.picked.get(conversation) == message.account:
			del self.picked[conversation]  # The user let go of it
		# The hub changes them between turns only: the agent starts again with the new ones, resuming its session
		live = self.processes.get(conversation)
		if live and (live.choice != choice or self.picked.get(conversation, live.account.name) != live.account.name):
			await live.close()
			del self.processes[conversation]
		process = self.process_of(conversation, message.session, message.account, choice, message.cwd)
		try:
			await process.ensure_started()
		except (OSError, ValueError, TimeoutError):
			self.processes.pop(conversation, None)
			await process.close()
			raise

		switched = message.account and self.pool.find(message.account).engine != process.account.engine
		if message.history and (message.moved or switched or (not process.resumed and conversation not in self.told)):
			text = message.history + text
		elif process.resumed and (notice := message.notice):
			text = notice + text
		self.told.add(conversation)
		await process.send(text, images_of(message.images))

	def process_of(self, conversation: str, session: str, account: str, choice: Choice, cwd: str = "") -> Agent:
		""" The conversation's agent, on the account the pool chooses, started on its first prompt. """
		if live := self.processes.get(conversation):
			return live
		wanted, picked = account or self.pool.preferred or self.pool.accounts[0].name, self.picked.pop(conversation, "")
		if (chosen := self.pool.for_model(wanted, choice.model, picked)).name == picked:
			self.picked[conversation] = picked
		session = self.resumable(session, self.pool.find(account) if account else chosen, chosen)

		if chosen.engine == "codex":
			process: Agent = CodexProcess(conversation, session, chosen, self.machine, self.tell, cwd, self.relay.servers)
			# Codex has no hook that asks the PC whether the user must be asked first
			process.denied = list(ACTING_TOOLS)
		else:
			role = f"{PROMPT.format(machine=self.machine)}\n{instructions()}".strip()
			options = [*self.relay.options(), "--permission-mode", "auto", *choice.options(self.model), "--append-system-prompt", role]
			process = Process(conversation, session, chosen, self.tell, options, environment(chosen.config, chosen.token, cwd), cwd)
		process.choice, process.permission_wait_s = choice, self.permission_wait_s
		return self.processes.setdefault(conversation, process)

	def resumable(self, session: str, named: Account, chosen: Account) -> str:
		""" The session as the `chosen` account resumes it, empty for one of another engine or of another Codex home, whose new session
		is told the history. The hub may name the account just picked, so a Claude transcript is looked for on all of them. """
		if chosen.engine != named.engine or (chosen.engine == "codex" and (chosen != named or self.pool.transcripts(session))):
			return ""
		for account in self.pool.accounts:
			if chosen.engine == account.engine == "claude":
				transcripts.carry(session, account.projects, chosen.projects)
		return session

	async def tell(self, engine: Agent, told: Told) -> None:
		""" Passes an agent's event to the hub, and moves its conversation to another account when its own hit its limits. """
		# Only the PC's core reads a start and a request's whole input, which its own agents tell
		if isinstance(told, stream.Started | stream.Asked):
			return
		match told:
			case to_hub.Died():
				# Before the await below, in which a prompt may start the conversation's agent again
				self.processes.pop(engine.conversation, None)
			case to_hub.Session() if engine.account.engine == "codex":
				await self.send(account_list(self.pool))
			case to_hub.Limits(used=used, allowed=allowed, resets=resets):
				self.pool.update(engine.account.name, used, resets, allowed=allowed)
			case _:
				pass
		await self.deliver(to_hub.ENCODER.encode(to_hub.Event(conversation=engine.conversation, event=told)).decode())
		telling = asyncio.ensure_future(shell_tasks.tell_live(self, engine.conversation))
		self.telling.add(telling)
		telling.add_done_callback(self.telling.discard)
		if isinstance(told, to_hub.Reply | to_hub.Failed):
			self.copy_soon(engine.conversation)
		if isinstance(told, to_hub.Failed) and engine.limited and engine.account.engine == "claude":
			await self.switch_account(engine, told.retry_at)

	async def switch_account(self, process: Agent, reset: int) -> None:
		conversation, name = process.conversation, process.account.name
		self.pool.exhaust(name, conversation, reset)
		self.picked = {key: account for key, account in self.picked.items() if (key, account) != (conversation, name)}
		if self.pool.for_model(name, "", self.picked.get(conversation, "")) == process.account:
			return

		await process.close()
		del self.processes[conversation]
		fresh = self.process_of(conversation, process.session, name, process.choice, str(process.cwd))
		LOG.info("Conversation %s goes on with the account %s", conversation[:8], fresh.account.name)
		await fresh.start()
		if fresh.resumed:
			await fresh.send(to_runner.CONTINUE)

	def copy_all(self) -> None:
		""" Brings up to date the copies of every conversation this machine holds, once the hub told the sizes it has. """
		for conversation, entry in self.known.items():
			if entry.runner == self.machine and not entry.child:
				self.copy_soon(conversation)

	def copy_soon(self, conversation: str) -> None:
		""" Brings the hub's copy of a conversation up to date on a thread of its own, at a low priority. """
		if conversation in self.copying or self.loop is None:
			return
		self.copying.add(conversation)
		task = asyncio.ensure_future(asyncio.to_thread(self.copy_now, conversation))
		task.add_done_callback(lambda _task: self.copying.discard(conversation))

	def copy_now(self, conversation: str) -> None:
		lower_priority()
		if not self.copier.known.wait(SEND_WAIT_S) or not (found := shell_tasks.transcript_of(self, conversation)):
			return
		for piece in self.copier.pieces(conversation, *found):
			if not self.send_now(piece):
				self.copier.lost()
				return

	def send_now(self, piece: to_runner.Copy | to_hub.Uncopy | to_hub.Child | to_hub.Event) -> bool:
		""" Sends the hub a message from a thread, and says whether it went. """
		socket, loop = self.socket, self.loop
		if socket is None or loop is None:
			return False
		try:
			asyncio.run_coroutine_threadsafe(socket.send(to_hub.ENCODER.encode(piece).decode()), loop).result(SEND_WAIT_S)
		except (OSError, WebSocketException, TimeoutError, concurrent.futures.CancelledError):
			return False
		return True

	async def close(self) -> None:
		for process in list(self.processes.values()):
			await process.close()
		self.processes.clear()


# Functions
def main() -> None:
	from clairechan.runner.cli import main as start
	start()

