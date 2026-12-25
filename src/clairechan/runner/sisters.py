""" The sister sessions of a runner's machine, started there by `claude --bg`. Nothing tells the runner of them:
it reads what the folder of each Claude account keeps, and tells the hub their state and their steps. """
# Imports
import asyncio
import logging
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, assert_never

import msgspec
import stouputils as stp

from clairechan.claude_code import Choice, background, terminal
from clairechan.conversations.accounts import Pool
from clairechan.hub_protocol import sister_asks, sister_jobs, to_hub, to_runner
from clairechan.hub_protocol.connection import images_of
from clairechan.hub_protocol.events import with_pictures
from clairechan.hub_protocol.sisters import CHILD_PREFIX, MADE_STATE, News, Teller, account_of, job_of, made
from clairechan.paths import APP_DATA
from clairechan.runner import shell_tasks

if TYPE_CHECKING:
	from clairechan.runner.client import Runner

# Constants
type Asked = (
	to_runner.ChildPrompt | to_runner.Model | to_runner.Promote | to_runner.Stop | to_runner.Background | to_runner.Verdict
)
""" What the hub asks of a sister session, as of any conversation. """
LOG: logging.Logger = logging.getLogger("clairechan.runner")
POLL_S: float = 3.0
AT_REST: Path = APP_DATA / "sisters.json"
""" When each sister session told at rest was last written, by its id: it is read again only once it worked since,
so that one deleted on the hub stays deleted. """
FORGOTTEN_S: float = 7 * 86400.0
""" How long ago a session the hub never had may have ended and still be told: a machine keeps its old ones for months. """


# Classes
@dataclass(frozen=True)
class Sister:
	""" What the machine keeps of a sister session, read at one moment. """
	id: str
	conversation: str
	""" Its conversation on the hub. """
	config: Path | None
	""" The folder of the Claude account it runs on, None for the default login. """
	job: background.Job
	process: background.Row | None
	""" None once its process ended. """


class Sisters:
	""" What the hub is told of a machine's sister sessions, over one connection. A single thread at a time calls `scan`. """

	def __init__(
		self, machine: str, pool: Pool, send: Callable[[to_hub.Child | to_hub.Event], bool], kept: Mapping[str, list[str]],
	) -> None:
		self.machine, self.pool, self.send_now = machine, pool, send
		self.teller = Teller(self.send, pool, kept)
		self.news: dict[tuple[str, Path | None], News] = {}
		""" What was read of each session, by its id and its account's folder: one that changed account is read again there. """
		self.listed: set[str] = set()
		""" The sessions the hub was seen to have: one it has no more was deleted there. """
		self.at_rest = msgspec.json.decode(AT_REST.read_bytes(), type=dict[str, datetime]) if AT_REST.exists() else {}

	def scan(self, known: Mapping[str, to_runner.Listed]) -> list[str]:
		""" Tells what changed since the last call, and gives the conversations of the sessions at work that went on.

		Args:
			known: The hub's conversations, by their id.
		"""
		named = {child_id: entry.conversation for child_id, entry in made().items()}
		found = [
			Sister(child_id, named.get(child_id, CHILD_PREFIX + child_id), config, job, live.get(child_id))
			for config in self.pool.configs for live in [background.live(config)] for child_id, job in background.jobs(config).items()
		]
		sisters = {sister.conversation: sister for sister in found}
		# One the hub believes at work here, of which no account keeps anything, was removed
		for conversation, entry in known.items():
			if entry.child == "running" and entry.runner == self.machine and conversation not in sisters:
				self.send(to_hub.Child(conversation=conversation, title=entry.title, state="done"))
		return [conversation for conversation, sister in sisters.items() if self.follow(sister, known.get(conversation))]

	def follow(self, sister: Sister, entry: to_runner.Listed | None) -> bool:
		""" Tells what a session did since the last call, and says whether it is at work and went on. """
		if entry:
			self.listed.add(sister.id)
		elif sister.id in self.listed:
			self.listed.discard(sister.id)
			self.news.pop((sister.id, sister.config), None)
			self.teller.kept.pop(sister.conversation, None)

		try:
			working = sister.process is not None and background.awake(sister.process)
			return (working or not self.settled(sister, entry)) and self.tell(sister)
		except ConnectionError:
			raise
		except Exception:
			LOG.exception("Following the sister session %s failed, reading it again", sister.id)
			return False

	def settled(self, sister: Sister, entry: to_runner.Listed | None) -> bool:
		""" Whether nothing is left to tell of a session at rest. """
		if entry is None:
			return sister.id in self.at_rest or time.time() - sister.job.updated_at.timestamp() > FORGOTTEN_S
		return entry.child != "running" and self.at_rest.get(sister.id) == sister.job.updated_at

	def tell(self, sister: Sister) -> bool:
		job = sister.job
		ended = background.Row(job.state) if job.state in background.ENDED else None
		row = sister.process or ended or background.row_of(sister.id, sister.config)
		state = "running" if background.awake(row) else "failed" if row.state == "failed" else "done"

		news = self.news.setdefault((sister.id, sister.config), News(sister.id, job.name or sister.id, self.pool, sister.config))
		sent = news.sent
		for told in news.of(msgspec.structs.replace(row, session_id=row.session_id or job.session_id), state):
			self.teller.tell(told)
		if state == "running":
			return news.sent > sent

		self.at_rest[sister.id] = job.updated_at
		with stp.super_open(AT_REST, "wb") as file:
			file.write(msgspec.json.encode(self.at_rest))
		return False

	def send(self, child: to_hub.Child | to_hub.Event) -> None:
		if not self.send_now(child):
			# What was sent last may be lost: all is told again, of which the hub leaves what it has
			self.news.clear()
			self.teller.kept.clear()
			raise ConnectionError("the hub went away")


# Functions
def start(runner: Runner, kept: Mapping[str, list[str]]) -> None:
	""" Tells the hub the sister sessions of this machine for as long as this connection lasts, from the steps it has `kept`. """
	following = asyncio.ensure_future(follow(runner, kept))
	runner.telling.add(following)
	following.add_done_callback(runner.telling.discard)


def held(runner: Runner, conversation: str) -> bool:
	""" Whether the hub lists the conversation as a sister session. """
	return bool((entry := runner.known.get(conversation)) and entry.child)


def ask(runner: Runner, message: Asked) -> None:
	""" Does what the hub asks of a sister session of this machine, which takes seconds, without holding its other messages. """
	asking = asyncio.ensure_future(on_message(runner, message))
	runner.telling.add(asking)
	asking.add_done_callback(runner.telling.discard)


async def on_message(runner: Runner, message: Asked) -> None:
	conversation, entry = message.conversation, runner.known.get(message.conversation)
	if not entry or (not entry.child and not isinstance(message, to_runner.Promote)) or (entry.child and not job_of(conversation)):
		return

	# In its settings, where a change of its window is written later
	window = {"autoCompactWindow": entry.autocompact} if entry.autocompact else {}
	options = background.with_settings([*runner.relay.options(), "--permission-mode", "auto"], sister_asks.settings() | window)
	try:
		if not entry.child:
			# The same message makes a conversation a sister session, and a sister session a conversation
			await runner.forget(conversation)
			await asyncio.to_thread(sister_jobs.start, entry, runner.pool, options)
			await runner.send(to_hub.Child(
				conversation=conversation, title=entry.title, state=MADE_STATE, session=entry.session, cwd=entry.cwd,
			))
			return

		if isinstance(message, to_runner.ChildPrompt) and not account_of(conversation, runner.pool):
			# Its job is gone, as a restart of the machine may leave it: it starts again on its session, then takes the message
			await asyncio.to_thread(sister_jobs.start, entry, runner.pool, options)
		account = account_of(conversation, runner.pool)
		await asyncio.to_thread(do, runner.pool, job_of(conversation), message)
		if isinstance(message, to_runner.Promote):
			await runner.send(to_hub.Adopt(conversation=conversation, title=entry.title))
			await runner.send(to_hub.Event(conversation=conversation, event=to_hub.Session(session=entry.session, account=account)))
	except sister_jobs.RefusedError as why:
		await runner.send(to_hub.Event(conversation=conversation, event=to_hub.Failed(text=str(why))))


def do(pool: Pool, child_id: str, message: Asked) -> None:
	""" Does to a sister session what the hub asks, as the PC's face does to its own. """
	match message:
		case to_runner.ChildPrompt(text=text, images=images):
			sister_jobs.tell(child_id, with_pictures(text, images_of(images)), pool)
		case to_runner.Stop():
			sister_jobs.press(child_id, terminal.ESCAPE, pool)
		case to_runner.Background():
			sister_jobs.press(child_id, terminal.BACKGROUND, pool)
		case to_runner.Verdict(request=request, allowed=allowed, answers=answers):
			sister_jobs.answer(child_id, request, pool, allowed=allowed, answers=answers)
		case to_runner.Model(model=model, effort=effort, autocompact=window, account=account):
			choice = Choice.offered(model, effort, autocompact=window)
			if account:
				sister_jobs.move(child_id, account, pool, choice)
			elif choice != Choice():
				sister_jobs.restart(child_id, choice, pool)
		case to_runner.Promote():
			sister_jobs.release(child_id, pool)
		case _:
			assert_never(message)


async def follow(runner: Runner, kept: Mapping[str, list[str]]) -> None:
	sisters, socket = Sisters(runner.machine, runner.pool, runner.send_now, kept), runner.socket
	while runner.socket is socket:
		try:
			advanced = await asyncio.to_thread(sisters.scan, dict(runner.known))
			await asyncio.gather(*(shell_tasks.tell_live(runner, conversation) for conversation in advanced))
		except ConnectionError as error:
			LOG.warning("The sister sessions are told again later (%s)", error)
		except Exception:
			LOG.exception("Reading the sister sessions failed, reading them again in %d s", POLL_S)
		await asyncio.sleep(POLL_S)

