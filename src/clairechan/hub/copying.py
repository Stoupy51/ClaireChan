""" What the hub does with the copies of the conversations' transcripts (`agents.copies`): it keeps the copy of each conversation
a runner holds and passes those the server holds on to the PC, works out from its copy what the turn of a terminal session used,
gives a conversation's copy to the machine it moves to, which then resumes it whole, and suggests that move to the user
once the machine that holds it stays away while prompts wait for it.
"""
# Imports
import asyncio
import base64
import contextlib
import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Protocol, cast

from starlette.websockets import WebSocket
from stouputils.typing import JsonDict

from clairechan.claude_code import stream, transcripts
from clairechan.conversations.copies import PIECE_BYTES, TIDY_EVERY_S, Copies, lower_priority
from clairechan.hub.push import notification
from clairechan.hub.store import Conversation, Store
from clairechan.hub_protocol.events import usage_of
from clairechan.hub_protocol.settings import COPIES_DAYS, COPIES_GB, TAKEOVER_MINUTES

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
PC: str = "pc"
""" The machine that keeps a copy of the conversations the others hold. """
TURN_WAIT_S: float = 15.0
""" How long the copy of a terminal session's turn may take to reach the hub after its Stop hook, before it is read as it is. """
FRESH_WAIT_S: float = 10.0
""" How long a move waits for the machine that holds the conversation to bring its copy up to date. """
WINDOW: int = 200_000
""" The context window assumed for a model none of whose conversations was measured yet. """


# Classes
class Notifier(Protocol):
	async def send(self, payload: JsonDict) -> None: ...


class HubCore(Protocol):
	""" What `Copying` needs of the hub. """
	store: Store
	runners: dict[str, WebSocket]
	contexts: dict[str, JsonDict]
	late: set[str]
	queues: dict[str, list[JsonDict]]

	async def send_runner(self, name: str, message: JsonDict) -> bool: ...

	async def broadcast(self, message: JsonDict) -> None: ...

	async def on_runner_event(self, runner: str, message: JsonDict) -> None: ...

	def notifier(self) -> Notifier | None: ...


class Copying:
	""" The copies of the conversations the runners hold, and what the hub does with them. """

	def __init__(self, hub: HubCore, root: Path) -> None:
		self.hub = hub
		self.copies = Copies(root)
		self.days, self.total_bytes = float(COPIES_DAYS), COPIES_GB * 1e9
		self.takeover_s = TAKEOVER_MINUTES * 60
		self.tidying: asyncio.Task[None] | None = None
		self.turns: dict[str, asyncio.Task[None]] = {}
		""" The terminal turns whose usage waits for their copy, by conversation. """
		self.fresh: dict[str, asyncio.Event] = {}
		""" The moves waiting for a conversation's copy to be brought up to date, by conversation. """
		self.suggested: dict[str, asyncio.Task[None]] = {}
		""" The conversations whose machine is late, waiting to suggest resuming them elsewhere. """

	# The copies
	async def connected(self, runner: str) -> None:
		""" Tells a runner that connects the sizes held of the conversations it holds, which it goes on from. """
		held = [conversation.id for conversation in self.hub.store.conversations() if conversation.runner == runner]
		await self.hub.send_runner(runner, {"kind": "copies", "held": await asyncio.to_thread(self.copies.held, held)})
		if self.tidying is None:
			self.tidying = asyncio.create_task(self.tidy())

	async def tidy(self) -> None:
		while True:
			await asyncio.to_thread(self.tidy_now)
			await asyncio.sleep(TIDY_EVERY_S)

	def tidy_now(self) -> None:
		lower_priority()
		try:
			self.copies.tidy(self.days, self.total_bytes)
		except OSError as error:
			LOG.warning("The copies could not be tidied: %s", error)

	async def on_copy(self, runner: str, message: JsonDict) -> None:
		""" Keeps a piece of the copy of a conversation the runner holds, and passes it on to the PC when the runner is another. """
		conversation = self.hub.store.conversation(str(message["conversation"]))
		if conversation is None or conversation.runner != runner:
			return
		try:
			held = await asyncio.to_thread(self.copies.write, runner, message)
		except ValueError as error:
			LOG.warning("A copy's piece from %s refused: %s", runner, error)
			return
		if self.hub.store.conversation(conversation.id) is None:
			# Deleted while the piece was written
			await asyncio.to_thread(self.copies.delete, conversation.id)
			return
		if held is not None:
			copied = {"kind": "copied", "conversation": conversation.id, "file": message["file"], "size": held}
			await self.hub.send_runner(runner, copied)
			return
		if runner != PC and PC in self.hub.runners:
			await self.hub.send_runner(PC, {**message, "kind": "copy"})
		if (event := self.fresh.get(conversation.id)) and self.complete(conversation):
			event.set()
		if conversation.id in self.turns and message["file"] == f"{message.get('session')}.jsonl":
			await self.measure_turn(conversation, final=False)

	async def on_uncopy(self, runner: str, message: JsonDict) -> None:
		""" Deletes the copy of a conversation the rules of the machine that holds it keep there, and the PC's. """
		conversation = self.hub.store.conversation(str(message["conversation"]))
		if conversation is not None and conversation.runner == runner:
			await self.delete(conversation.id)

	async def delete(self, conversation_id: str) -> None:
		await asyncio.to_thread(self.copies.delete, conversation_id)
		if PC in self.hub.runners:
			await self.hub.send_runner(PC, {"kind": "uncopy", "conversation": conversation_id})

	async def on_mirror(self, runner: str, message: JsonDict) -> None:
		""" Sends the PC, once it connects, what it lacks of the copies of the conversations other machines hold,
		as it tells the sizes it has (`mirror`: `held`). """
		if runner != PC:
			return
		mirrored: dict[str, dict[str, int]] = message.get("held") or {}
		for conversation in self.hub.store.conversations():
			if conversation.runner in ("", PC) or not self.copies.has(conversation.id):
				continue
			for piece in await asyncio.to_thread(list, self.pieces(conversation, mirrored.get(conversation.id, {}), "copy")):
				if not await self.hub.send_runner(PC, piece):
					return

	def pieces(self, conversation: Conversation, held: dict[str, int], kind: str, cwd: str | None = None) -> Iterator[JsonDict]:
		""" The messages of a `kind` that carry what a machine holding `held` of the copy of a conversation lacks of it. """
		folder = self.copies.files(conversation.id)
		meta = self.copies.meta(conversation.id)
		if folder is None:
			return
		for name, size in sorted(self.copies.sizes(conversation.id).items()):
			offset = held.get(name, 0)
			offset = 0 if offset > size else offset
			for start, data in read_from(folder / name, offset, size):
				yield {
					"kind": kind, "conversation": conversation.id, "session": meta.get("session", ""),
					"cwd": meta.get("cwd", "") if cwd is None else cwd, "file": name, "offset": start, "size": size,
					"data": base64.b64encode(data).decode(), **({"restart": True} if start == 0 and held.get(name) else {}),
				}

	# What a terminal session's turn used
	async def terminal_turn_ended(self, conversation_id: str) -> None:
		""" Asks the PC for the copy of a terminal session whose turn ended, and works out what the turn used once it arrives. """
		conversation = self.hub.store.conversation(conversation_id)
		if conversation is None or conversation.runner != PC or PC not in self.hub.runners:
			return
		if waiting := self.turns.pop(conversation_id, None):
			waiting.cancel()
		self.turns[conversation_id] = asyncio.create_task(self.measure_later(conversation_id))
		await self.hub.send_runner(PC, {"kind": "copy_wanted", "conversation": conversation_id})

	async def measure_later(self, conversation_id: str) -> None:
		await asyncio.sleep(TURN_WAIT_S)
		if conversation := self.hub.store.conversation(conversation_id):
			await self.measure_turn(conversation, final=True)

	async def measure_turn(self, conversation: Conversation, *, final: bool) -> None:
		""" Tells what the turn that ended used, read from the copy once it holds the turn's end, or as it is when `final`. """
		path = await asyncio.to_thread(self.copies.transcript, conversation.id)
		if path is None:
			return
		spent, context, model = await asyncio.to_thread(lambda: stream.spent_in_transcript(transcripts.last_turn(path)))
		if not spent.duration_ms and not final:
			return

		# Told once: the wait for the copy ends with the first read that holds the turn's end
		if (waiting := self.turns.pop(conversation.id, None)) and not final:
			waiting.cancel()
		if not spent.steps:
			return

		await self.hub.on_runner_event(conversation.runner, {
			"conversation": conversation.id, "type": "usage", **usage_of(spent, context, model, conversation.account),
		})
		fixed = await asyncio.to_thread(first_context, path)
		await self.hub.on_runner_event(conversation.runner, {
			"conversation": conversation.id, "type": "context", **self.estimate(model, context, fixed),
		})

	def estimate(self, model: str, used: int, fixed: int) -> JsonDict:
		""" What fills a terminal session's context, as `stream.breakdown` shapes it: the total its last step read,
		what its first one read as the part it always reads, its system prompt, tools and memory, and the rest as messages.
		The window is the one measured for a conversation on the same model, `WINDOW` until one was. """
		same = [known for known in self.hub.contexts.values() if known.get("model") == model and known.get("window")]
		measured = [int(known["window"]) for known in same]
		window = measured[-1] if measured else WINDOW
		window = max(window, used)
		fixed = min(fixed, used)
		categories = [
			{"id": "fixed", "name": "System, tools and memory", "tokens": fixed, "kind": "used"},
			{"id": "messages", "name": "Messages", "tokens": used - fixed, "kind": "used"},
			{"id": "free_space", "name": "Free space", "tokens": window - used, "kind": "free"},
		]
		return {
			"model": model, "used": used, "window": window, "categories": categories,
			"mcp_tools": [], "mcp_deferred": [], "agents": [], "estimated": True,
		}

	# Moving a conversation with its copy
	async def carry(self, conversation: Conversation, runner: str, cwd: str) -> JsonDict | None:
		""" Gives the machine a conversation moves to the copy of its session, brought up to date first by the machine that held it
		when it is connected and the copy lacks something. Returns what the `moved` event tells:
		None when there is no whole copy to give, the new machine then being told the history. """
		before = conversation.runner
		if before in self.hub.runners and before != runner and not self.complete(conversation):
			self.fresh[conversation.id] = asyncio.Event()
			await self.hub.send_runner(before, {"kind": "copy_wanted", "conversation": conversation.id})
			with contextlib.suppress(TimeoutError):
				await asyncio.wait_for(self.fresh[conversation.id].wait(), FRESH_WAIT_S)
			self.fresh.pop(conversation.id, None)
		# Handed over before it is read, so that no late piece of the machine it leaves gets into what is given
		if not self.complete(conversation) or not await asyncio.to_thread(self.copies.hand, conversation.id, runner):
			return None

		for piece in await asyncio.to_thread(list, self.pieces(conversation, {}, "carry", cwd)):
			if not await self.hub.send_runner(runner, piece):
				return None
			# The PC keeps it over any older copy, as it keeps what the other machines hold: their pieces then extend it
			if before == PC:
				await self.hub.send_runner(PC, {**piece, "kind": "copy", "restart": True})
		session = str(self.copies.meta(conversation.id).get("session") or "")
		carried = {"kind": "carried", "conversation": conversation.id, "session": session, "cwd": cwd, "account": conversation.account}
		if not await self.hub.send_runner(runner, carried):
			return None
		path = await asyncio.to_thread(self.copies.transcript, conversation.id)
		servers = sorted(await asyncio.to_thread(servers_of, path)) if path else []
		return {"session": session, "from": before, "runner": runner, "folder": cwd, "servers": servers}

	def complete(self, conversation: Conversation) -> bool:
		""" Whether the copy holds the conversation up to its last reply, as far as the hub knows when it ended,
		with none of its files cut short. """
		meta = self.copies.meta(conversation.id)
		if not meta.get("sizes") or not meta.get("session") or meta.get("cut"):
			return False
		replies = [event for event in self.hub.store.events(conversation.id) if event["kind"] in ("reply", "failed")]
		return not replies or float(meta.get("updated") or 0) >= float(replies[-1]["at"]) - 1

	# Suggesting a move
	def late(self, conversation_id: str) -> None:
		""" The machine of a conversation stayed away past the hub's grace with prompts waiting: once `takeover_s` passed,
		the user is notified that another machine may resume it. """
		if conversation_id not in self.suggested:
			self.suggested[conversation_id] = asyncio.create_task(self.suggest_later(conversation_id))

	async def suggest_later(self, conversation_id: str) -> None:
		try:
			await asyncio.sleep(self.takeover_s)
			conversation = self.hub.store.conversation(conversation_id)
			if conversation is None or conversation_id not in self.hub.late or not self.hub.queues.get(conversation_id):
				return
			others = [name for name in self.hub.runners if name != conversation.runner]
			if not others:
				return

			await self.hub.broadcast({"kind": "takeover", "conversation": conversation_id, "runner": others[0]})
			if notifier := self.hub.notifier():
				minutes = round(self.takeover_s / 60)
				text = f"{conversation.runner} is away for {minutes} min: open it to resume it on {others[0]}."
				await notifier.send(notification(conversation.title, text, conversation_id))
		finally:
			self.suggested.pop(conversation_id, None)


# Functions
def read_from(path: Path, offset: int, size: int) -> Iterator[tuple[int, bytes]]:
	""" The pieces of a file of a copy from `offset` up to `size`, each with where it starts, none once the copy was deleted. """
	try:
		file = path.open("rb")
	except FileNotFoundError:
		return
	with file:
		file.seek(offset)
		while offset < size and (data := file.read(min(PIECE_BYTES, size - offset))):
			yield offset, data
			offset += len(data)


def first_context(transcript: Path) -> int:
	""" What the first step of a conversation read: its system prompt, tools and memory, and its first prompt. """
	with transcript.open("rb") as file:
		for line in file:
			if b'"usage"' not in line:
				continue
			try:
				row: object = json.loads(line)
			except ValueError:
				continue
			message = cast(JsonDict, row).get("message") if isinstance(row, dict) else None
			if isinstance(message, dict) and "usage" in message and cast(JsonDict, message).get("model") != "<synthetic>":
				return transcripts.context_size(cast(JsonDict, message)["usage"])
	return 0


def servers_of(transcript: Path) -> set[str]:
	""" The MCP servers whose tools a conversation called, read from its transcript in pieces. """
	found: set[str] = set()
	with transcript.open("rb") as file:
		while data := file.read(8 * 1024 * 1024):
			found |= transcripts.servers_in(data)
	return found

