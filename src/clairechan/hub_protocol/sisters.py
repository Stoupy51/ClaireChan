""" What a machine tells the hub of its sister sessions, read from their transcripts: the same from the PC and from a runner. """
# Imports
import json
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime
from itertools import islice
from pathlib import Path
from typing import assert_never

import msgspec
import stouputils as stp

from clairechan.claude_code import CONFIG_VAR, background, stream, transcripts
from clairechan.claude_code.progress import Progress, Prompt, Reply, Step
from clairechan.claude_code.thinking import Thought
from clairechan.conversations.accounts import DEFAULT, Pool
from clairechan.hub_protocol import steps, to_hub
from clairechan.hub_protocol.events import outcome_of, tool_of
from clairechan.hub_protocol.sister_asks import Asks
from clairechan.paths import APP_DATA

# Constants
CHILD_PREFIX: str = "child-"
""" Put before the id `claude --bg` gives a child session to make its conversation's id on the hub. """
STEPS_BYTES: int = 4_000_000
""" The most a message's steps take, unless one alone is larger. The hub hangs up on a message over its `MESSAGE_BYTES`. """
MADE: Path = APP_DATA / "sisters_made.json"
""" Each sister session of this machine whose conversation on the hub is not named after it, by its id, as a `Made`. """
MADE_STATE: str = "made"
""" The `state` that tells the hub a conversation it holds is a sister session from now on, at rest. """


# Classes
class Made(msgspec.Struct, frozen=True):
	""" A sister session started on the session of a conversation the hub already had. """
	conversation: str
	session: str
	lines: int = 0
	""" How many lines the transcript of `session` held then: the hub keeps what they tell as the conversation's history. """


class News:
	""" What the hub is told of a child, each time something changed: its `state` ("running", "done" or "failed"),
	and once its session is known, its folder, the requests it waits on and the `events` its transcript gained,
	`start` being how many came before. """

	def __init__(self, child_id: str, name: str, pool: Pool, config: Path | None) -> None:
		self.child_id, self.name, self.pool = child_id, name, pool
		self.made = made().get(child_id)
		self.session = self.cwd = self.state = ""
		self.asks = Asks(child_id, config)
		self.asked: list[to_hub.Asked] | None = None
		self.told: tuple[object, ...] = ()
		""" What the hub was last told but the steps, as `status` gives it. """
		self.tail: transcripts.Tail | None = None
		self.progress = Progress()
		self.at = time.time()
		""" When the last step was written, in seconds since 1970. """
		self.sent = 0
		""" How many events the hub was told. """

	def of(self, row: background.Row, state: str) -> Iterator[to_hub.Child]:
		""" What changed since the last poll, in several parts when the transcript gained more than a `Tail` reads at once. """
		self.session, self.state = row.session_id or self.session, state
		if (asked := self.asks.read(row)) is not None:
			self.asked = asked
		if self.tail is None and self.session and (paths := self.pool.transcripts(self.session)):
			# The account it last ran on wrote the longest one
			self.tail = transcripts.Tail(max(paths, key=lambda path: path.stat().st_size), self.session)
			if self.made and self.made.session == self.session:
				self.tail.lines = self.made.lines
				with self.tail.transcript.open("rb") as file:
					self.tail.offset = sum(map(len, islice(file, self.made.lines)))

		events: list[dict[str, object]] = []
		while self.tail and (rows := self.tail.read()):
			if events:
				yield self.child(events)
			self.cwd = self.cwd or transcripts.folder_of_session(rows)
			events = [event for row in rows for event in self.events_of(row)]

		if state != "running":
			events += [kept(step, self.at) for step in self.progress.end()]
		if events or self.told != self.status():
			yield self.child(events)

	def status(self) -> tuple[object, ...]:
		return self.session, self.cwd, self.state, self.asked

	def child(self, events: list[dict[str, object]]) -> to_hub.Child:
		self.told, start = self.status(), self.sent
		self.sent += len(events)
		return to_hub.Child(
			conversation=self.made.conversation if self.made else CHILD_PREFIX + self.child_id, title=self.name, state=self.state,
			session=self.session, cwd=self.cwd, start=start, events=events, asked=self.asked,
		)

	def events_of(self, row: dict[str, object]) -> list[dict[str, object]]:
		""" The steps of an entry, then the outcomes of the tool calls it answers that failed or returned pictures.
		The reply a prompt ends was written before that prompt, with the last step. """
		found = [
			*self.progress.steps([row]), *(each for each in stream.read(json.dumps(row)) if isinstance(each, stream.Result)),
		]
		if not found:
			return []
		before, self.at = self.at, datetime.fromisoformat(str(row["timestamp"])).timestamp() if "timestamp" in row else time.time()
		return [kept(step, before if isinstance(step, Reply) else self.at) for step in found]


class Teller:
	""" Tells the hub what the sister sessions run with, and the steps of theirs that it does not keep yet. """

	def __init__(
		self, send: Callable[[to_hub.Child | to_hub.Event], None], pool: Pool, kept: Mapping[str, list[str]] | None = None,
	) -> None:
		self.send, self.pool = send, pool
		self.kept: dict[str, list[str]] = dict(kept or {})
		""" The digests of the steps the hub keeps of each conversation, as it told them, then as they are sent. """
		self.accounts: dict[str, str] = {}
		""" The account the hub was last told each conversation's session runs on. """

	def tell(self, child: to_hub.Child) -> None:
		""" Sends the state of a session, and those the hub lacks of its steps: all of them, or those after its `start` first ones,
		told before. Their screenshots may fill several messages, each following the one before. """
		child = self.with_choice(child)
		self.tell_steps(child)
		account = account_of(child.conversation, self.pool)
		if child.session and account and self.accounts.get(child.conversation) != account:
			self.send(to_hub.Event(conversation=child.conversation, event=to_hub.Session(session=child.session, account=account)))
			self.accounts[child.conversation] = account

	def tell_steps(self, child: to_hub.Child) -> None:
		before = self.kept.get(child.conversation, [])
		told = before[:child.start] + steps.digests(child.events)
		first = steps.shared(told, before)
		if first < len(told):
			self.kept[child.conversation] = told

		size, events = 0, child.events
		for number in range(first, len(told)):
			length = len(to_hub.ENCODER.encode(events[number - child.start]))
			if number > first and size + length > STEPS_BYTES:
				self.send(msgspec.structs.replace(child, start=first, events=events[first - child.start:number - child.start]))
				first, size = number, 0
			size += length
		self.send(msgspec.structs.replace(child, start=first, events=events[first - child.start:]))

	def with_choice(self, child: to_hub.Child) -> to_hub.Child:
		""" With what its session runs with, as the job kept by the Claude account that holds it tells, empty when none does. """
		child_id = job_of(child.conversation)
		found = (background.flags_of(child_id, {CONFIG_VAR: str(config)} if config else {}) for config in self.pool.configs)
		choice = background.choice_of(next((flags for flags in found if flags), list[str]()))
		return msgspec.structs.replace(child, model=choice.model, effort=choice.effort)


# Functions
def account_of(conversation: str, pool: Pool) -> str:
	""" The Claude account whose folder keeps the job of a conversation's sister session, empty when none does. """
	child_id = job_of(conversation)
	held = [config for config in pool.configs if background.job_file(child_id, {CONFIG_VAR: str(config or "")}).exists()]
	names = {account.config: account.name for account in pool.accounts if account.engine == "claude"}
	return names.get(held[0], DEFAULT) if held else ""


def made() -> dict[str, Made]:
	return msgspec.json.decode(MADE.read_bytes(), type=dict[str, Made]) if MADE.exists() else {}


def keep_made(child_id: str, entry: Made | None) -> None:
	""" Keeps the conversation of a sister session, None once it is one no more, in place of what was kept of either. """
	kept = {key: each for key, each in made().items() if key != child_id and (not entry or each.conversation != entry.conversation)}
	with stp.super_open(MADE, "wb") as file:
		file.write(msgspec.json.encode(kept | ({child_id: entry} if entry else {})))


def job_of(conversation: str) -> str:
	""" The id of the sister session a conversation of the hub is, as `claude --bg` gave it, empty for one that is none. """
	found = next((child_id for child_id, entry in made().items() if entry.conversation == conversation), "")
	return found or (conversation.removeprefix(CHILD_PREFIX) if conversation.startswith(CHILD_PREFIX) else "")


def conversation_of(child_id: str) -> str:
	""" The conversation of a sister session on the hub. """
	return entry.conversation if (entry := made().get(child_id)) else CHILD_PREFIX + child_id


def kept(step: Step | stream.Result, at: float) -> dict[str, object]:
	""" A step as the hub keeps it, with when it was written.

	>>> kept(Prompt("Lance les tests."), 5.0)
	{'kind': 'prompt', 'text': 'Lance les tests.', 'at': 5.0}
	"""
	match step:
		case Prompt(text):
			event: to_hub.Events = to_hub.Prompt(text=text)
		case stream.Said(text):
			event = to_hub.Said(text=text)
		case Thought(text):
			event = to_hub.Thought(text=text)
		case stream.Used(tool, tool_input, use):
			event = tool_of(tool, tool_input, use)
		case stream.Result():
			event = outcome_of(step)
		case Reply(text):
			event = to_hub.Reply(text=text)
		case _:
			assert_never(step)
	return {**msgspec.to_builtins(event), "at": at}

