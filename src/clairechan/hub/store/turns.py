""" How far the last turn of a conversation is, and what happened lately in all of them, read from their histories. """
# Imports
import sqlite3
import time
from collections.abc import Iterable

import msgspec

from clairechan.conversations.permission import Asked
from clairechan.hub.store.conversations import ASKS, Conversations

# Constants
MOMENTS: str = "kind IN ('prompt', 'asked', 'reply', 'failed', 'died')"
""" The events that start, hold up or end a turn, written as the index `moments` has them: SQLite then reads them by time. """


# Classes
class Asking(msgspec.Struct, frozen=True, omit_defaults=True):
	""" What a request asks, of the detail its devices show (`conversations.permission.Detail`). """
	tool: str = ""
	""" Its tool by a readable name. """
	subtitle: str = ""
	questions: list[Asked] = []


class Step(msgspec.Struct, frozen=True, omit_defaults=True):
	""" An event of a history as the live view reads it: the fields of its kind are set, the others stay empty. """
	id: int = 0
	kind: str = ""
	at: float = 0
	""" In seconds since 1970. """
	conversation: str = ""
	""" Set by `moments` alone. """
	text: str = ""
	tool: str = ""
	input: dict[str, object] = {}
	request: str = ""
	detail: Asking = Asking()


class Turns(Conversations):
	def active(self, since: float) -> list[str]:
		""" The sister sessions that run, and the conversations a turn of which started, asked or ended since `since`
		and since the user dismissed them. """
		rows = self.db.execute(
			"SELECT id FROM conversations WHERE child = 'running' UNION "
			f"SELECT conversation FROM events AS moment WHERE at >= ? AND {MOMENTS} "
			"AND at > COALESCE((SELECT at FROM dismissed WHERE conversation = moment.conversation), 0)",
			(since,),
		)
		return [row[0] for row in rows]

	def dismiss(self, conversation_id: str) -> None:
		""" Takes a conversation out of `active` until a turn of it starts, asks or ends. """
		with self.db:
			self.db.execute("INSERT OR REPLACE INTO dismissed (conversation, at) VALUES (?, ?)", (conversation_id, time.time()))

	def turn_start(self, conversation_id: str) -> Step:
		""" The prompt that started a conversation's last turn, an empty step when its history holds none. """
		rows = self.db.execute(
			"SELECT id, kind, data, at FROM events WHERE conversation = ? AND kind = 'prompt' ORDER BY id DESC LIMIT 1",
			(conversation_id,),
		)
		return next(iter(steps_of(rows)), Step())

	def tool_calls(self, conversation_id: str, after: int) -> int:
		counted = "SELECT COUNT(*) FROM events WHERE conversation = ? AND id > ? AND kind = 'tool'"
		return self.db.execute(counted, (conversation_id, after)).fetchone()[0]

	def first_tools(self, conversation_id: str, after: int, limit: int) -> list[str]:
		""" The names of the first tools a conversation called after the event numbered `after`. """
		rows = self.db.execute(
			"SELECT json_extract(data, '$.tool') FROM events WHERE conversation = ? AND id > ? AND kind = 'tool' ORDER BY id LIMIT ?",
			(conversation_id, after, limit),
		)
		return [row[0] for row in rows]

	def steps(self, conversation_id: str, after: int, kinds: tuple[str, ...], last: int = -1) -> list[Step]:
		""" The `last` events of these kinds that follow the one numbered `after` in a conversation, all of them by default,
		oldest first. """
		rows = self.db.execute(
			f"SELECT id, kind, data, at FROM events WHERE conversation = ? AND id > ? AND kind IN ({', '.join('?' * len(kinds))}) "
			"ORDER BY id DESC LIMIT ?",
			(conversation_id, after, *kinds, last),
		)
		return steps_of(rows)[::-1]

	def open_asks(self, conversation_id: str, after: int) -> list[Step]:
		""" The requests asked after the event numbered `after` that nothing settled since, oldest first. """
		found: dict[str, Step] = {}
		for step in self.steps(conversation_id, after, ASKS):
			found.pop(step.request, None)
			if step.kind == "asked":
				found[step.request] = step
		return list(found.values())

	def moments(self, since: float, last: int) -> list[Step]:
		""" The `last` events that started a conversation, asked something or ended a turn since `since`, oldest first,
		each with its conversation. """
		rows = self.db.execute(
			f"SELECT id, kind, data, at, conversation FROM events AS moment WHERE at >= ? AND {MOMENTS} AND (kind != 'prompt' "
			"OR NOT EXISTS (SELECT 1 FROM events WHERE conversation = moment.conversation AND id < moment.id)) "
			"ORDER BY at DESC, id DESC LIMIT ?",
			(since, last),
		).fetchall()[::-1]
		return [
			msgspec.structs.replace(step, conversation=row["conversation"]) for row, step in zip(rows, steps_of(rows), strict=True)
		]


# Functions
def steps_of(rows: Iterable[sqlite3.Row]) -> list[Step]:
	""" The events of these rows, each with its number, kind and time. """
	return [
		msgspec.structs.replace(msgspec.json.decode(row["data"], type=Step), id=row["id"], kind=row["kind"], at=row["at"])
		for row in rows
	]

