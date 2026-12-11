""" `clairechan-runner`: connects this machine to the hub, runs the conversations it gives, and tells it what they do.

Its token, from `clairechan-hub pair <machine> --role runner`, is read from `CLAIRECHAN_TOKEN`,
or from the file `runner.token` of `APP_DATA`.
"""
# Imports
import argparse
import asyncio
import concurrent.futures
import logging
import os
from pathlib import Path
from typing import Any, assert_never

from websockets.exceptions import WebSocketException

from clairechan.claude_code import Choice, environment, instructions, stream, transcripts
from clairechan.conversations.accounts import Pool
from clairechan.conversations.copies import Copies, Rules
from clairechan.conversations.disk import lower_priority
from clairechan.conversations.registry import folder_of
from clairechan.engines.codex_process import CodexProcess
from clairechan.engines.engine import PROMPT, Engine, Told
from clairechan.engines.process import Process
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import Socket, images_of, serve
from clairechan.hub_protocol.copier import Copier, Sent
from clairechan.hub_protocol.handoff import handoff
from clairechan.hub_protocol.settings import RUNNER_TOKEN, SETTINGS, HubSettings, read_token
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
CONTINUE: str = "Continue."
""" What a conversation is told once it goes on with another account, after its turn failed on the limits of the first. """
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
		self.socket: Socket | None = None
		self.turns: dict[str, list[tuple[str, str]]] = {}
		""" The prompts and replies of each conversation since this runner started, told to an engine that takes it over. """
		self.told: set[str] = set()
		""" The conversations whose session here already knows their history. """
		self.unsent: list[str] = []
		""" The events told while the hub was out of reach, in order. """
		self.copier = Copier(rules or Rules())
		self.carried = Copies(carried)
		self.known: dict[str, to_runner.Listed] = {}
		""" The hub's conversations, by their id, as it last listed them. """
		self.copying: set[str] = set()
		""" The conversations whose copy is being brought up to date. """
		self.loop: asyncio.AbstractEventLoop | None = None

	async def connected(self) -> None:
		""" Sends the hub what it missed while it was out of reach. """
		self.loop = asyncio.get_running_loop()
		self.copier.lost()
		unsent, self.unsent = self.unsent, []
		for line in unsent:
			await self.deliver(line)
		await self.deliver(to_hub.ENCODER.encode(to_hub.Accounts(names=[account.name for account in self.pool.accounts])).decode())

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
			case to_runner.Copied():
				self.copier.on_copied(message)
			case to_runner.Prompt():
				await self.prompt(message)
			case to_runner.Verdict(conversation=conversation) if process := self.processes.get(conversation):
				await process.answer(message.request, allowed=message.allowed, answers=message.answers)
			case to_runner.Stop(conversation=conversation) if process := self.processes.get(conversation):
				await process.stop()
			case to_runner.Context(conversation=conversation) if process := self.processes.get(conversation):
				await process.measure()
			case to_runner.Forget(conversation=conversation):
				await self.forget(conversation)
			case to_runner.Conversations(conversations=entries):
				self.known = {entry.id: entry for entry in entries}
			case to_runner.Conversation():
				self.known[message.id] = message
			case to_runner.CopyWanted(conversation=conversation):
				self.copy_soon(conversation)
			case to_runner.Carry():
				await asyncio.to_thread(self.carried.write, self.machine, message)
			case to_runner.Carried():
				await self.take_carried(message)
			case to_runner.Prefer(account=account):
				self.pool.preferred = account
			case (
				to_runner.Rename() | to_runner.Focus() | to_runner.Deleted() | to_runner.Stop() | to_runner.Unqueue()
				| to_runner.Context() | to_runner.Model() | to_runner.Uncopy() | to_runner.Verdict()
				| to_runner.Copy() | to_runner.ChildPrompt() | to_runner.MatrixSet() | to_runner.Locate()
			):
				# Asked of a conversation this runner has no agent for, or of the PC's app only
				pass
			case _:
				assert_never(message)

	async def forget(self, conversation: str) -> None:
		""" Drops what this runner keeps of a conversation, and stops its agent. """
		self.told.discard(conversation)
		self.turns.pop(conversation, None)
		if process := self.processes.pop(conversation, None):
			await process.close()

	async def prompt(self, message: to_runner.Prompt) -> None:
		""" Sends a prompt, after the history of the conversation when its session here is a new one. """
		conversation, text = message.conversation, message.text
		choice = Choice.offered(message.model, message.effort)
		# The hub changes them between turns only: the agent starts again with the new ones, resuming its session
		if (live := self.processes.get(conversation)) and live.choice != choice:
			await live.close()
			del self.processes[conversation]
		process = self.process_of(conversation, message.session, message.account, choice, message.cwd)
		await process.ensure_started()
		self.turns.setdefault(conversation, []).append(("User", text))
		if message.history and (message.moved or (not process.resumed and conversation not in self.told)):
			text = message.history + text
		elif process.resumed and (notice := message.notice):
			text = notice + text
		self.told.add(conversation)
		await process.send(text, images_of(message.images))

	def process_of(self, conversation: str, session: str, account: str, choice: Choice, cwd: str = "") -> Agent:
		""" The conversation's agent, on the account the pool chooses, started on its first prompt. A session of another engine
		cannot be resumed, nor one of another Codex home: the new session is then told the history. """
		if live := self.processes.get(conversation):
			return live
		chosen = self.pool.choose(account or self.pool.preferred or self.pool.accounts[0].name)
		previous = self.pool.find(account) if account else chosen
		if chosen.engine != previous.engine:
			session = ""
		elif chosen != previous and session and chosen.engine == "claude":
			transcripts.carry(session, previous.projects, chosen.projects)

		if chosen.engine == "codex":
			process: Agent = CodexProcess(conversation, session, chosen, self.model, self.machine, self.tell, cwd)
		else:
			prompt = f"{PROMPT.format(machine=self.machine)}\n{instructions()}".strip()
			options = ["--permission-mode", "auto", *choice.options(self.model), "--append-system-prompt", prompt]
			process = Process(conversation, session, chosen, self.tell, options, environment(chosen.config, chosen.token), cwd)
		process.choice, process.permission_wait_s = choice, self.permission_wait_s
		return self.processes.setdefault(conversation, process)

	async def tell(self, engine: Agent, told: Told) -> None:
		""" Passes an agent's event to the hub, and moves its conversation to another account when its own hit its limits. """
		# Only the PC's core reads a start and a request's whole input, which its own agents tell
		if isinstance(told, stream.Started | stream.Asked):
			return
		match told:
			case to_hub.Died():
				# Before the await below, in which a prompt may start the conversation's agent again
				self.processes.pop(engine.conversation, None)
			case to_hub.Limits(used=used, allowed=allowed):
				self.pool.update(engine.account.name, used, allowed=allowed)
			case to_hub.Reply(text=text):
				self.turns.setdefault(engine.conversation, []).append(("Claire", text))
			case _:
				pass
		await self.deliver(to_hub.ENCODER.encode(to_hub.Event(conversation=engine.conversation, event=told)).decode())
		match told:
			case to_hub.Failed() if engine.limited:
				self.copy_soon(engine.conversation)
				await self.switch_account(engine)
			case to_hub.Reply() | to_hub.Failed():
				self.copy_soon(engine.conversation)
			case _:
				pass

	async def switch_account(self, process: Agent) -> None:
		""" Goes on with another account that has room, of the same engine when one does, telling a new session the history. """
		self.pool.exhaust(process.account.name)
		account = self.pool.choose(process.account.name)
		if account == process.account:
			return
		LOG.info("Conversation %s goes on with the account %s", process.conversation[:8], account.name)
		await process.close()
		del self.processes[process.conversation]
		fresh = self.process_of(process.conversation, process.session, process.account.name, process.choice, str(process.cwd))
		await fresh.start()
		await fresh.send(CONTINUE if fresh.resumed else handoff(self.turns.get(process.conversation, [])) + CONTINUE)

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
		if not self.copier.known.wait(SEND_WAIT_S) or not (found := self.transcript_of(conversation)):
			return
		for piece in self.copier.pieces(conversation, *found):
			if not self.send_now(piece):
				self.copier.lost()
				return

	def transcript_of(self, conversation: str) -> tuple[Path, str] | None:
		""" The transcript of a conversation's session on this machine, with the folder it works in, None for one of Codex. """
		process = self.processes.get(conversation)
		entry = self.known.get(conversation, to_runner.Listed(id=conversation))
		session = (process.session if process else "") or entry.session
		if not session or (process and process.account.engine != "claude"):
			return None
		cwd = str(process.cwd) if process else entry.cwd
		claude = [account for account in self.pool.accounts if account.engine == "claude"]
		found = [path for account in claude for path in transcripts.sessions(session, account.projects)]
		return (found[0], cwd) if found else None

	def send_now(self, piece: to_runner.Copy | to_hub.Uncopy) -> bool:
		""" Sends the hub a message from a thread, and says whether it went. """
		socket, loop = self.socket, self.loop
		if socket is None or loop is None:
			return False
		try:
			asyncio.run_coroutine_threadsafe(socket.send(to_hub.ENCODER.encode(piece).decode()), loop).result(SEND_WAIT_S)
		except (OSError, WebSocketException, TimeoutError, concurrent.futures.CancelledError):
			return False
		return True

	async def take_carried(self, message: to_runner.Carried) -> None:
		""" Puts the copy of a conversation that moved to this machine where its next session resumes it, on its account. """
		conversation, session = message.conversation, message.session
		folder = await asyncio.to_thread(self.carried.files, conversation)
		if folder is None or not session:
			return
		await self.forget(conversation)
		claude = [account for account in self.pool.accounts if account.engine == "claude"]
		if not claude:
			return
		named = self.pool.find(message.account or claude[0].name)
		account = named if named.engine == "claude" else claude[0]
		where = folder_of(message.cwd)
		await asyncio.to_thread(transcripts.place, session, folder, account.projects, where)
		self.copier.sent[conversation] = Sent(sizes=await asyncio.to_thread(self.carried.sizes, conversation))
		await asyncio.to_thread(self.carried.delete, conversation)

	async def close(self) -> None:
		for process in list(self.processes.values()):
			await process.close()
		self.processes.clear()


# Functions
def main() -> None:
	parser = argparse.ArgumentParser(prog="clairechan-runner", description=__doc__)
	parser.add_argument("machine", help="The name its token was paired with: pc or server.")
	parser.add_argument("--hub", help=f"The hub's URL, that of {SETTINGS} when not given.")
	parser.add_argument("--model", default="opus")
	arguments = parser.parse_args()
	logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
	# Popped, so that neither the agents nor the commands they run inherit it
	token = os.environ.pop("CLAIRECHAN_TOKEN", "") or read_token()
	if not token:
		raise SystemExit(f"No token: set CLAIRECHAN_TOKEN or write it in {RUNNER_TOKEN}")
	settings = HubSettings(arguments.hub) if arguments.hub else HubSettings.load()
	if not settings.url:
		raise SystemExit(f"No hub URL in {SETTINGS}: run clairechan-setup --mode hub")
	rules = Rules(settings.own_remotes, settings.never_copied, settings.private_tools)
	pool = Pool.load().share_config()
	runner = Runner(arguments.machine, arguments.model, pool, rules, permission_wait_s=settings.permission_wait_s)
	asyncio.run(serve(runner, settings.runners, token))

