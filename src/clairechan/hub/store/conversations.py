""" The conversations the hub keeps, and what was said in each. """
# Imports
import time
import uuid
from dataclasses import asdict, dataclass, fields

import msgspec
from stouputils.typing import JsonDict

from clairechan.hub.store.files import Files
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.handoff import handoff

# Constants
CHILD_STATES: tuple[str, ...] = ("running", "done", "failed")
""" What a child session of the PC is, as its runner tells it: the hub only shows what it did, never sends it a prompt. """


# Classes
# Changes as the hub receives its prompts, moves it and takes the user's choices
@dataclass
class Conversation:
	id: str
	title: str = ""
	runner: str = ""
	""" The machine whose Claude Code holds it, empty before its first prompt. """
	session: str = ""
	""" The session that machine resumes it from, empty until it starts one. """
	account: str = ""
	updated: float = 0.0
	cwd: str = ""
	""" The folder its sessions work in on the machine that started it, empty for her own folder. """
	pinned: bool = False
	""" Whether the user put it on the server, which then keeps it while the PC is connected. """
	child: str = ""
	""" One of `CHILD_STATES` for a child session started in the background, empty for a conversation. """
	model: str = ""
	effort: str = ""
	reviewer: str = ""
	""" Both as the user picked them, empty for the default of the machine that runs it. """

	def public(self) -> to_runner.Listed:
		""" What a client is told of it. """
		return msgspec.convert(self, to_runner.Listed, from_attributes=True)


# Constants
FIELDS: tuple[str, ...] = tuple(field.name for field in fields(Conversation))
""" The columns of a conversation, named as its fields. """
COLUMNS: str = ", ".join(FIELDS)
SAVE: str = (
	f"INSERT INTO conversations ({COLUMNS}) VALUES ({', '.join(f':{name}' for name in FIELDS)}) "
	f"ON CONFLICT (id) DO UPDATE SET {', '.join(f'{name} = excluded.{name}' for name in FIELDS)}"
)
""" Keeps a conversation under its id, from `asdict` of it. """


# Classes
class Conversations(Files):
	def create(self, title: str = "") -> Conversation:
		conversation = Conversation(str(uuid.uuid4()), title=title.strip(), updated=time.time())
		self.save(conversation)
		return conversation

	def save(self, conversation: Conversation) -> None:
		with self.db:
			self.db.execute(SAVE, asdict(conversation))

	def delete(self, conversation_id: str) -> bool:
		""" Forgets a conversation, its history, the pictures pasted in it and what its turns used,
		and says whether there was one. """
		pictures = [name for event in self.events(conversation_id) for name in msgspec.convert(event.get("images") or [], list[str])]
		with self.db:
			self.db.execute("DELETE FROM events WHERE conversation = ?", (conversation_id,))
			self.db.execute("DELETE FROM usage WHERE conversation = ?", (conversation_id,))
			found = self.db.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,)).rowcount > 0
		for name in pictures:
			if path := self.image(name):
				path.unlink(missing_ok=True)
		return found

	def conversation(self, conversation_id: str) -> Conversation | None:
		row = self.db.execute(f"SELECT {COLUMNS} FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
		return msgspec.convert(dict(row), Conversation, strict=False) if row else None

	def conversations(self) -> list[Conversation]:
		""" The conversations, the last used first. """
		rows = self.db.execute(f"SELECT {COLUMNS} FROM conversations ORDER BY updated DESC").fetchall()
		return [msgspec.convert(dict(row), Conversation, strict=False) for row in rows]

	def add_event(self, conversation_id: str, kind: str, data: JsonDict) -> int:
		""" Keeps what happened in a conversation, and returns its number. """
		with self.db:
			cursor = self.db.execute(
				"INSERT INTO events (conversation, kind, data, at) VALUES (?, ?, ?, ?)",
				(conversation_id, kind, msgspec.json.encode(data).decode(), time.time()),
			)
		return cursor.lastrowid or 0

	def add_events(self, conversation_id: str, events: list[tuple[str, JsonDict]]) -> None:
		""" Keeps many events of a conversation at once, by their kind and fields, in one transaction. """
		now = time.time()
		rows = [(conversation_id, kind, msgspec.json.encode(data).decode(), now) for kind, data in events]
		with self.db:
			self.db.executemany("INSERT INTO events (conversation, kind, data, at) VALUES (?, ?, ?, ?)", rows)

	def delete_event(self, event_id: int) -> None:
		with self.db:
			self.db.execute("DELETE FROM events WHERE id = ?", (event_id,))

	def event(self, event_id: int) -> JsonDict | None:
		""" An event by its number, with its conversation, None when there is no such event. """
		row = self.db.execute("SELECT id, conversation, kind, data, at FROM events WHERE id = ?", (event_id,)).fetchone()
		if not row:
			return None
		return {
			"id": row["id"], "conversation": row["conversation"], "kind": row["kind"], "at": row["at"],
			**msgspec.json.decode(row["data"], type=dict[str, object]),
		}

	def events(self, conversation_id: str, after: int = 0, skip: int = 0) -> list[JsonDict]:
		""" What happened in a conversation after the event numbered `after`, oldest first, leaving out the `skip` first ones. """
		rows = self.db.execute(
			"SELECT id, kind, data, at FROM events WHERE conversation = ? AND id > ? ORDER BY id LIMIT -1 OFFSET ?",
			(conversation_id, after, skip),
		).fetchall()
		return [
			{"id": row["id"], "kind": row["kind"], "at": row["at"], **msgspec.json.decode(row["data"], type=dict[str, object])}
			for row in rows
		]

	def handoff(self, conversation_id: str) -> str:
		""" What a session that takes the conversation over without resuming it is told: its last prompts and replies. """
		return handoff([
			(role_of(event["kind"]), str(event["text"]))
			for event in self.events(conversation_id) if event["kind"] in ("prompt", "reply") and event.get("text")
		])


# Functions
def role_of(kind: str) -> str:
	return "User" if kind == "prompt" else "Claire"

