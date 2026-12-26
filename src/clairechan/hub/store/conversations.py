""" The conversations the hub keeps, and what was said in each. """
# Imports
import base64
import re
import time
import uuid
from collections.abc import Mapping
from dataclasses import asdict, dataclass, fields

import msgspec
from stouputils.typing import JsonDict

from clairechan.hub.store.files import Files
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.handoff import handoff
from clairechan.hub_protocol.pictures import IMAGE_TYPES

# Constants
PAGE_TURNS: int = 15
CHILD_STATES: tuple[str, ...] = ("running", "done", "failed")
""" What a child session is, as its runner tells it: the hub only shows what it did, never sends it a prompt. """
ASKS: tuple[str, ...] = ("asked", "answered", "expired")
""" The events of a permission request. """
UNTOLD: tuple[str, ...] = (*ASKS, "user_voice", "her_voice", "call_ended")
""" The events the transcript of a session does not tell. """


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
	autocompact: int = 0
	""" The tokens its context fills before it is compacted, 0 for the default of the machine that runs it. """
	resume_at: int = 0
	""" Unix seconds when the hub tells it to go on after its plan's limits, 0 unless the user asked for that. """
	account_picked: bool = False
	""" Whether the user picked `account` by hand, until its machine tells that the conversation goes on with another. """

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
ADD_EVENT: str = "INSERT INTO events (conversation, kind, data, at) VALUES (?, ?, ?, ?)"


# Functions
def event_row(conversation_id: str, kind: str, data: Mapping[str, object]) -> tuple[object, ...]:
	""" What `ADD_EVENT` takes.

	>>> event_row("c1", "said", {"text": "Oui", "at": 5.0})
	('c1', 'said', '{"text":"Oui"}', 5.0)
	"""
	fields = {key: value for key, value in data.items() if key != "at"}
	return conversation_id, kind, msgspec.json.encode(fields).decode(), data.get("at") or time.time()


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
		""" Forgets a conversation, its history, the pictures pasted in it, what its turns used and the idea it works on,
		and says whether there was one. """
		pictures = [name for event in self.events(conversation_id) for name in msgspec.convert(event.get("images") or [], list[str])]
		with self.db:
			for table in ("events", "usage", "works", "dismissed"):
				self.db.execute(f"DELETE FROM {table} WHERE conversation = ?", (conversation_id,))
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
		""" Keeps what happened in a conversation, now unless its fields tell when (`at`), and returns its number. """
		with self.db:
			cursor = self.db.execute(ADD_EVENT, event_row(conversation_id, kind, data))
		return cursor.lastrowid or 0

	def add_events(self, conversation_id: str, events: list[tuple[str, JsonDict]]) -> None:
		""" Keeps many events of a conversation at once, by their kind and fields as `add_event` takes them, in one transaction. """
		with self.db:
			self.db.executemany(ADD_EVENT, [event_row(conversation_id, kind, data) for kind, data in events])

	def delete_event(self, event_id: int) -> None:
		with self.db:
			self.db.execute("DELETE FROM events WHERE id = ?", (event_id,))

	def undoable_clear(self, conversation_id: str) -> tuple[int, str] | None:
		""" The event number of the last clear of context that no prompt or move followed, and the session it left. """
		row = self.db.execute(
			"SELECT id, kind, data FROM events WHERE conversation = ? AND kind IN ('cleared', 'prompt', 'moved') "
			"ORDER BY id DESC LIMIT 1",
			(conversation_id,),
		).fetchone()
		if not row or row["kind"] != "cleared":
			return None
		session = msgspec.json.decode(row["data"], type=dict[str, str]).get("session")
		return None if session is None else (row["id"], session)

	def event(self, event_id: int) -> JsonDict | None:
		""" An event by its number, with its conversation, None when there is no such event. """
		row = self.db.execute("SELECT id, conversation, kind, data, at FROM events WHERE id = ?", (event_id,)).fetchone()
		if not row:
			return None
		return {
			"id": row["id"], "conversation": row["conversation"], "kind": row["kind"], "at": row["at"],
			**msgspec.json.decode(row["data"], type=dict[str, object]),
		}

	def search(self, query: str) -> list[dict[str, object]]:
		words = re.findall(r"\w+", query[:200])
		if not words:
			return []
		rows = self.db.execute(
			"SELECT e.conversation, e.id, snippet(messages, 0, '', '', '...', 16) AS excerpt "
			"FROM messages JOIN events e ON e.id = messages.rowid WHERE messages MATCH ? ORDER BY messages.rowid DESC LIMIT 50",
			(" ".join(f'"{word}"*' for word in words[:12]),),
		)
		return [dict(row) for row in rows]

	def page_start(self, conversation_id: str, before: int, through: int) -> int:
		""" Keep each turn with its tools and approvals, including the turn selected in search results. """
		rows = self.db.execute(
			"SELECT id FROM events WHERE conversation = ? AND id < ? AND kind = 'prompt' ORDER BY id DESC LIMIT ?",
			(conversation_id, min(before, through + 1) if through else before, PAGE_TURNS + 1),
		).fetchall()
		return rows[-2]["id"] - 1 if len(rows) > PAGE_TURNS else 0

	def events(
		self, conversation_id: str, after: int = 0, skip: int = 0, *, before: int = 2**63 - 1, without: tuple[str, ...] = (),
	) -> list[JsonDict]:
		""" What happened in a conversation after the event numbered `after`, oldest first, leaving out the kinds of `without`,
		then the `skip` first ones. """
		rows = self.db.execute(
			"SELECT id, kind, data, at FROM events WHERE conversation = ? AND id > ? AND id < ? "
			f"AND kind NOT IN ({', '.join('?' * len(without))}) ORDER BY id LIMIT -1 OFFSET ?",
			(conversation_id, after, before, *without, skip),
		).fetchall()
		return [
			{"id": row["id"], "kind": row["kind"], "at": row["at"], **msgspec.json.decode(row["data"], type=dict[str, object])}
			for row in rows
		]

	def texts(self, conversation_id: str) -> list[str]:
		""" Every text of a conversation's events that holds a slash, what was said and the tools' inputs alike, the last first. """
		rows = self.db.execute(
			"SELECT tree.atom FROM events, json_tree(events.data) AS tree WHERE conversation = ? AND tree.type = 'text' "
			"AND (tree.atom LIKE '%/%' OR tree.atom LIKE '%\\%') ORDER BY events.id DESC",
			(conversation_id,),
		)
		return [row["atom"] for row in rows]

	def made_sister(self, conversation_id: str) -> int:
		""" The number of the event at which a conversation last became a sister session, 0 for one that started as one:
		the steps its transcript tells are those that follow it. """
		return self.db.execute(
			"SELECT COALESCE(MAX(id), 0) FROM events WHERE conversation = ? AND kind = 'sister'", (conversation_id,),
		).fetchone()[0]

	def handoff(self, conversation_id: str, *, pictures: bool) -> tuple[str, list[to_runner.Picture]]:
		""" The history a session that does not resume the conversation is told: what came after its last clear of context. """
		roles = {
			"prompt": "User", "reply": "Claire", "said": "Claire",
			"user_voice": "User, in a call", "her_voice": "Claire, in a call",
		}
		turns: list[tuple[str, str]] = []
		images: list[to_runner.Picture] = []
		last_clear = self.db.execute(
			"SELECT COALESCE(MAX(id), 0) FROM events WHERE conversation = ? AND kind = 'cleared'", (conversation_id,),
		).fetchone()[0]
		for event in self.events(conversation_id, after=last_clear):
			kind = str(event["kind"])
			if kind == "thought":
				continue
			body = event["text"] if kind in roles else msgspec.json.encode(event).decode()
			turns.append((roles.get(kind, kind), body))
			if not pictures:
				continue

			for name in event.get("images", []):
				if path := self.image(name):
					media = next(key for key, ext in IMAGE_TYPES.items() if name.endswith("." + ext))
					images.append(to_runner.Picture(type=media, data=base64.b64encode(path.read_bytes()).decode()))
					turns.append(("Image", f"{len(images)} ({name})"))

		return handoff(turns), images

