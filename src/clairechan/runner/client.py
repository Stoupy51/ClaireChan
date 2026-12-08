""" `clairechan-runner`: connects this machine to the hub, runs the conversations it gives, and tells it what they do.

Its token, from `clairechan-hub pair <machine> --role runner`, is read from `CLAIRECHAN_TOKEN`,
or from the file `runner.token` of `APP_DATA`.
"""
# Imports
import argparse
import asyncio
import concurrent.futures
import json
import logging
import os
from functools import partial
from pathlib import Path
from typing import Any, Protocol, cast

from stouputils.typing import JsonDict
from websockets.exceptions import WebSocketException

from clairechan.agents.accounts import Pool
from clairechan.agents.conversations import folder_of
from clairechan.agents.copies import Copier, Copies, Rules, Sent, lower_priority
from clairechan.agents.handoff import handoff
from clairechan.claude_code import Choice, transcripts
from clairechan.claude_code.stream import Image
from clairechan.config import APP_DATA
from clairechan.hub.settings import SETTINGS, HubSettings
from clairechan.runner.codex_process import CodexProcess
from clairechan.runner.engine import Engine
from clairechan.runner.process import Process

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
TOKEN_FILE: Path = APP_DATA / "runner.token"
RETRY_S: tuple[float, ...] = (1, 2, 5, 10, 30)
""" The waits before connecting again after the hub went away, the last one repeated. """
CONTINUE: str = "Continue."
""" What a conversation is told once it goes on with another account, after its turn failed on the limits of the first. """
UNSENT: int = 1000
""" The most events kept while the hub is out of reach, sent once it is back: the oldest go first beyond. """
CARRIED: Path = APP_DATA / "carried"
""" Where the copy of a conversation that moves to this machine is put together before its session takes it. """
SEND_WAIT_S: float = 60.0


# Classes
class Socket(Protocol):
	async def send(self, message: str) -> None: ...


class Handler(Protocol):
	""" What stays connected to the hub as a runner: this command's `Runner`, or the PC app's core. """
	machine: str
	socket: Socket | None

	async def handle(self, message: dict[str, object]) -> None: ...

	async def connected(self) -> None:
		""" Called each time the connection to the hub opens, with `socket` set. """
		...


class Runner:
	""" The conversations this machine runs, and the accounts they run on, of either engine. """

	def __init__(self, machine: str, model: str, pool: Pool, rules: Rules | None = None, carried: Path = CARRIED) -> None:
		self.machine, self.model, self.pool = machine, model, pool
		self.processes: dict[str, Engine[Any]] = {}
		self.socket: Socket | None = None
		self.turns: dict[str, list[tuple[str, str]]] = {}
		""" The prompts and replies of each conversation since this runner started, told to an engine that takes it over. """
		self.told: set[str] = set()
		""" The conversations whose session here already knows their history. """
		self.unsent: list[str] = []
		""" The events told while the hub was out of reach, in order. """
		self.copier = Copier(rules or Rules())
		self.carried = Copies(carried)
		self.known: dict[str, dict[str, object]] = {}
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

	async def deliver(self, line: str) -> None:
		""" Sends the hub a line, or keeps it for when the hub is back, so that the agent's events are read on meanwhile. """
		if self.socket and not self.unsent:
			try:
				await self.socket.send(line)
				return
			except (OSError, WebSocketException) as error:
				LOG.warning("Hub lost while telling it an event (%s)", error)
		self.unsent = [*self.unsent, line][-UNSENT:]

	async def handle(self, message: dict[str, object]) -> None:
		""" Carries out what the hub asks. """
		conversation = str(message.get("conversation", ""))
		if self.copier.on_message(message):
			if message.get("kind") == "copies":
				self.copy_all()
			return
		match message.get("kind"):
			case "prompt":
				await self.prompt(conversation, message)
			case "verdict" if process := self.processes.get(conversation):
				answers = cast(JsonDict | None, message.get("answers"))
				await process.answer(str(message["request"]), bool(message["allowed"]), answers=answers)
			case "stop" if process := self.processes.get(conversation):
				await process.stop()
			case "context" if process := self.processes.get(conversation):
				await process.measure()
			case "close" | "forget":
				await self.forget(conversation)
			case "conversations":
				entries = cast(list[dict[str, object]], message.get("conversations") or [])
				self.known = {str(entry["id"]): entry for entry in entries}
			case "conversation":
				self.known[str(message["id"])] = message
			case "copy_wanted":
				self.copy_soon(conversation)
			case "carry":
				await asyncio.to_thread(self.carried.write, self.machine, message)
			case "carried":
				await self.take_carried(conversation, message)
			case "rename" | "focus" | "deleted" | "stop" | "unqueue" | "context" | "model" | "uncopy":
				pass
			case _:
				LOG.warning("Unknown message from the hub: %s", message.get("kind"))

	async def forget(self, conversation: str) -> None:
		""" Drops what this runner keeps of a conversation, and stops its agent. """
		self.told.discard(conversation)
		self.turns.pop(conversation, None)
		if process := self.processes.pop(conversation, None):
			await process.close()

	async def prompt(self, conversation: str, message: dict[str, object]) -> None:
		""" Sends a prompt, after the history of the conversation when its session here is a new one. """
		text, history = str(message["text"]), str(message.get("history") or "")
		session, account, cwd = (str(message.get(key) or "") for key in ("session", "account", "cwd"))
		choice = Choice.of(message)
		# The hub changes them between turns only: the agent starts again with the new ones, resuming its session
		if (live := self.processes.get(conversation)) and live.choice != choice:
			await live.close()
			del self.processes[conversation]
		process = self.process_of(conversation, session, account, choice, cwd)
		if process.process is None:
			await process.start()
		self.turns.setdefault(conversation, []).append(("User", text))
		if history and (message.get("moved") or (not process.resumed and conversation not in self.told)):
			text = history + text
		elif process.resumed and (notice := str(message.get("notice") or "")):
			text = notice + text
		self.told.add(conversation)
		await process.send(text, images_of(message))

	def process_of(self, conversation: str, session: str, account: str, choice: Choice, cwd: str = "") -> Engine[Any]:
		""" The conversation's agent, on the account the pool chooses, started on its first prompt. A session of another engine
		cannot be resumed, nor one of another Codex home: the new session is then told the history. """
		if live := self.processes.get(conversation):
			return live
		chosen = self.pool.choose(account or self.pool.accounts[0].name)
		previous = self.pool.find(account) if account else chosen
		if chosen.engine != previous.engine:
			session = ""
		elif chosen != previous and session and chosen.engine == "claude":
			transcripts.carry(session, previous.projects, chosen.projects)
		engine = CodexProcess if chosen.engine == "codex" else Process
		process = engine(conversation, session, chosen, self.model, self.machine, partial(self.tell, conversation), cwd)
		process.choice = choice
		self.processes[conversation] = process
		return process

	async def tell(self, conversation: str, kind: str, fields: dict[str, object]) -> None:
		""" Passes a conversation's event to the hub, and moves the conversation to another account when its own hit its limits. """
		process = self.processes.get(conversation)
		if kind == "died":
			# Before the await below, in which a prompt may start the conversation's agent again
			self.processes.pop(conversation, None)
		if kind == "limits" and process:
			self.pool.update(process.account.name, dict_of_floats(fields["used"]), allowed=bool(fields["allowed"]))
		if kind == "reply":
			self.turns.setdefault(conversation, []).append(("Claire", str(fields.get("text", ""))))
		await self.deliver(json.dumps({"kind": "event", "conversation": conversation, "type": kind, **fields}))
		if kind in ("reply", "failed"):
			self.copy_soon(conversation)
		if kind == "failed" and process and process.limited:
			await self.switch_account(process)

	async def switch_account(self, process: Engine[Any]) -> None:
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
			if entry.get("runner") == self.machine and not entry.get("child"):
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
		entry = self.known.get(conversation, {})
		session = (process.session if process else "") or str(entry.get("session") or "")
		if not session or (process and process.account.engine != "claude"):
			return None
		cwd = str(process.cwd) if process else str(entry.get("cwd") or "")
		claude = [account for account in self.pool.accounts if account.engine == "claude"]
		found = [path for account in claude for path in transcripts.sessions(session, account.projects)]
		return (found[0], cwd) if found else None

	def send_now(self, piece: dict[str, object]) -> bool:
		""" Sends the hub a message from a thread, and says whether it went. """
		socket, loop = self.socket, self.loop
		if socket is None or loop is None:
			return False
		try:
			asyncio.run_coroutine_threadsafe(socket.send(json.dumps(piece)), loop).result(SEND_WAIT_S)
		except (OSError, WebSocketException, TimeoutError, concurrent.futures.CancelledError):
			return False
		return True

	async def take_carried(self, conversation: str, message: dict[str, object]) -> None:
		""" Puts the copy of a conversation that moved to this machine where its next session resumes it, on its account. """
		folder = await asyncio.to_thread(self.carried.files, conversation)
		session = str(message.get("session") or "")
		if folder is None or not session:
			return
		await self.forget(conversation)
		claude = [account for account in self.pool.accounts if account.engine == "claude"]
		if not claude:
			return
		named = self.pool.find(str(message.get("account") or claude[0].name))
		account = named if named.engine == "claude" else claude[0]
		where = folder_of(str(message.get("cwd") or ""))
		await asyncio.to_thread(transcripts.place, session, folder, account.projects, where)
		self.copier.sent[conversation] = Sent(sizes=await asyncio.to_thread(self.carried.sizes, conversation))
		await asyncio.to_thread(self.carried.delete, conversation)

	async def close(self) -> None:
		for process in list(self.processes.values()):
			await process.close()
		self.processes.clear()


# Functions
def dict_of_floats(value: object) -> dict[str, float]:
	""" The used share of each window of an account's limits, as a runner event carries them.

	>>> dict_of_floats({"five_hour": 0.5}), dict_of_floats(None)
	({'five_hour': 0.5}, {})
	"""
	if not isinstance(value, dict):
		return {}
	return {str(key): float(number) for key, number in cast(dict[object, float], value).items()}


def images_of(message: dict[str, object]) -> list[Image]:
	""" The pictures a prompt of the hub carries, as `{"type": media type, "data": base64}`, skipping any that lacks either.

	>>> images_of({"images": [{"type": "image/jpeg", "data": "/9j/"}]}), images_of({})
	([('image/jpeg', '/9j/')], [])
	>>> images_of({"images": [{"type": "image/png"}, "x", {"type": "image/png", "data": 4}]})
	[]
	"""
	images = message.get("images")
	if not isinstance(images, list):
		return []
	pictures = [cast(dict[str, object], image) for image in cast(list[object], images) if isinstance(image, dict)]
	return [
		(str(image["type"]), str(image["data"])) for image in pictures
		if isinstance(image.get("type"), str) and isinstance(image.get("data"), str)
	]


def read_token() -> str:
	""" This machine's runner token, empty when it was never paired. """
	return TOKEN_FILE.read_text(encoding="utf-8").strip() if TOKEN_FILE.exists() else ""


async def serve(runner: Handler, url: str, token: str) -> None:
	""" Stays connected to the hub, connecting again whenever it goes away, and carries out what it asks. """
	from websockets.asyncio.client import connect

	failures = 0
	while True:
		try:
			async with connect(url, additional_headers={"Authorization": f"Bearer {token}"}, max_size=None) as socket:
				LOG.warning("Connected to the hub as %s", runner.machine)
				failures = 0
				runner.socket = socket
				await runner.connected()
				async for message in socket:
					await carry_out(runner, socket, message)
		except (OSError, WebSocketException) as error:
			LOG.warning("Hub unreachable (%s)", error)
		runner.socket = None
		await asyncio.sleep(RETRY_S[min(failures, len(RETRY_S) - 1)])
		failures += 1


async def carry_out(runner: Handler, socket: Socket, line: str | bytes) -> None:
	""" Carries out a message of the hub: what goes wrong ends that conversation's turn as failed, never the runner,
	only a lost connection reaching `serve`. """
	try:
		message: object = json.loads(line)
	except ValueError:
		LOG.warning("Unreadable message from the hub: %s", line[:300])
		return
	if not isinstance(message, dict):
		LOG.warning("Unreadable message from the hub: %s", line[:300])
		return
	message = cast(dict[str, object], message)
	try:
		await runner.handle(message)
	except Exception as error:
		LOG.exception("Could not carry out the hub's %s", message.get("kind"))
		if conversation := str(message.get("conversation") or ""):
			text = f"The runner failed: {str(error) or type(error).__name__}"
			await socket.send(json.dumps({"kind": "event", "conversation": conversation, "type": "failed", "text": text}))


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
		raise SystemExit(f"No token: set CLAIRECHAN_TOKEN or write it in {TOKEN_FILE}")
	settings = HubSettings(arguments.hub) if arguments.hub else HubSettings.load()
	if not settings.url:
		raise SystemExit(f"No hub URL in {SETTINGS}: run clairechan-setup --mode hub")
	rules = Rules(settings.own_remotes, settings.never_copied, settings.private_tools)
	runner = Runner(arguments.machine, arguments.model, Pool.load(), rules)
	asyncio.run(serve(runner, settings.runners, token))

