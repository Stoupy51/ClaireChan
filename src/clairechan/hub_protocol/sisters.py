""" What a machine tells the hub of its sister sessions, read from their transcripts: the same from the PC and from a runner. """
# Imports
import json
import time
from collections.abc import Callable, Iterator, Mapping
from datetime import datetime
from typing import assert_never

import msgspec

from clairechan.claude_code import background, stream, transcripts
from clairechan.claude_code.progress import Progress, Prompt, Reply, Step
from clairechan.claude_code.thinking import Thought
from clairechan.conversations.accounts import Pool
from clairechan.hub_protocol import steps, to_hub
from clairechan.hub_protocol.events import outcome_of, tool_of

# Constants
CHILD_PREFIX: str = "child-"
""" Put before the id `claude --bg` gives a child session to make its conversation's id on the hub. """
STEPS_BYTES: int = 4_000_000
""" The most a message's steps take, unless one alone is larger. The hub hangs up on a message over its `MESSAGE_BYTES`. """


# Classes
class News:
	""" What the hub is told of a child, each time something changed: its `state` ("running", "done" or "failed"),
	and once its session is known, its folder and the `events` its transcript gained, `start` being how many came before. """

	def __init__(self, child_id: str, name: str, pool: Pool) -> None:
		self.child_id, self.name, self.pool = child_id, name, pool
		self.session = self.cwd = self.state = ""
		self.told = ("", "", "")
		""" The session, the folder and the state the hub was last told. """
		self.tail: transcripts.Tail | None = None
		self.progress = Progress()
		self.at = time.time()
		""" When the last step was written, in seconds since 1970. """
		self.sent = 0
		""" How many events the hub was told. """

	def of(self, session: str, state: str) -> Iterator[to_hub.Child]:
		""" What changed since the last poll, in several parts when the transcript gained more than a `Tail` reads at once. """
		self.session, self.state = session or self.session, state
		if self.tail is None and self.session and (paths := self.pool.transcripts(self.session)):
			self.tail = transcripts.Tail(paths[0], self.session)

		events: list[dict[str, object]] = []
		while self.tail and (rows := self.tail.read()):
			if events:
				yield self.child(events)
			self.cwd = self.cwd or transcripts.folder_of_session(rows)
			events = [event for row in rows for event in self.events_of(row)]

		if state != "running":
			events += [kept(step, self.at) for step in self.progress.end()]
		if events or self.told != (self.session, self.cwd, self.state):
			yield self.child(events)

	def child(self, events: list[dict[str, object]]) -> to_hub.Child:
		self.told, start = (self.session, self.cwd, self.state), self.sent
		self.sent += len(events)
		return to_hub.Child(
			conversation=CHILD_PREFIX + self.child_id, title=self.name, state=self.state, session=self.session, cwd=self.cwd,
			start=start, events=events,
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

	def __init__(self, send: Callable[[to_hub.Child], None], pool: Pool, kept: Mapping[str, list[str]] | None = None) -> None:
		self.send, self.pool = send, pool
		self.kept: dict[str, list[str]] = dict(kept or {})
		""" The digests of the steps the hub keeps of each conversation, as it told them, then as they are sent. """

	def tell(self, child: to_hub.Child) -> None:
		""" Sends the state of a session, and those the hub lacks of its steps: all of them, or those after its `start` first ones,
		told before. Their screenshots may fill several messages, each following the one before. """
		child = self.with_choice(child)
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
		child_id = child.conversation.removeprefix(CHILD_PREFIX)
		found = (background.flags_of(child_id, {"CLAUDE_CONFIG_DIR": str(config)} if config else {}) for config in self.pool.configs)
		choice = background.choice_of(next((flags for flags in found if flags), list[str]()))
		return msgspec.structs.replace(child, model=choice.model, effort=choice.effort)


# Functions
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

