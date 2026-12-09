""" What the hub keeps in SQLite: the devices and their tokens, the conversations, and what was said in each. """
# Imports
import base64
import hashlib
import json
import re
import secrets
import sqlite3
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import cast

from stouputils.typing import JsonDict

from clairechan.hub_protocol.handoff import handoff

# Constants
SCHEMA: str = """
CREATE TABLE IF NOT EXISTS devices (
	id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, token TEXT NOT NULL UNIQUE,
	created REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0, issued REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS conversations (
	id TEXT PRIMARY KEY, title TEXT NOT NULL, runner TEXT NOT NULL, session TEXT NOT NULL,
	account TEXT NOT NULL, updated REAL NOT NULL, cwd TEXT NOT NULL DEFAULT '', pinned INTEGER NOT NULL DEFAULT 0,
	child TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '', effort TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS events (
	id INTEGER PRIMARY KEY, conversation TEXT NOT NULL, kind TEXT NOT NULL, data TEXT NOT NULL, at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS events_by_conversation ON events (conversation, id);
CREATE TABLE IF NOT EXISTS pushes (endpoint TEXT PRIMARY KEY, device INTEGER NOT NULL, subscription TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS usage (
	id INTEGER PRIMARY KEY, conversation TEXT NOT NULL, runner TEXT NOT NULL, account TEXT NOT NULL, model TEXT NOT NULL,
	input INTEGER NOT NULL, output INTEGER NOT NULL, cache_read INTEGER NOT NULL, cache_write INTEGER NOT NULL,
	cost REAL NOT NULL, duration_ms INTEGER NOT NULL, steps INTEGER NOT NULL, context INTEGER NOT NULL, at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS usage_by_time ON usage (at);
CREATE TABLE IF NOT EXISTS agents (
	agent TEXT PRIMARY KEY, session TEXT NOT NULL, description TEXT NOT NULL, model TEXT NOT NULL, turns INTEGER NOT NULL,
	peak_context INTEGER NOT NULL, input INTEGER NOT NULL, output INTEGER NOT NULL, cache_read INTEGER NOT NULL,
	cache_write INTEGER NOT NULL, at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS agents_by_time ON agents (at);
"""
USAGE: tuple[str, ...] = ("input", "output", "cache_read", "cache_write", "cost", "duration_ms", "steps", "context")
""" The numbers a turn's usage carries, as the runners tell them. """
TOTALS: str = (
	"COUNT(*), SUM(input), SUM(output), SUM(cache_read), SUM(cache_write), SUM(cost), SUM(duration_ms), SUM(steps), MAX(context)"
)
TOTAL_NAMES: tuple[str, ...] = (
	"turns", "input", "output", "cache_read", "cache_write", "cost", "duration_ms", "steps", "peak_context",
)
AGENT_COLUMNS: tuple[str, ...] = (
	"agent", "session", "description", "model", "turns", "peak_context", "input", "output", "cache_read", "cache_write", "at",
)
""" What the PC tells of a background agent, its last line of the usage log. """
AGENT_TOTALS: str = "COUNT(*), SUM(turns), MAX(peak_context), SUM(input), SUM(output), SUM(cache_read), SUM(cache_write)"
AGENT_NAMES: tuple[str, ...] = ("agents", "turns", "peak_context", "input", "output", "cache_read", "cache_write")
COLUMNS: str = "id, title, runner, session, account, updated, cwd, pinned, child, model, effort"
""" The columns of a conversation, in the order of `Conversation`'s fields. """
ROLES: tuple[str, ...] = ("client", "runner", "terminal")
""" What a device may do: talk to the conversations, run them, or, for a terminal's `claire`, post its hooks and past sessions. """
IMAGE_TYPES: dict[str, str] = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
""" The pictures a prompt may carry, by media type, with the extension each is kept under. """
IMAGE_NAME: re.Pattern[str] = re.compile(r"[0-9a-f]{32}\.(?:png|jpg|webp|gif)")
""" The name the hub gives a kept picture, the only one an image request may ask for. """
EXPIRING: str = "client"
""" The role whose tokens expire: a phone's or a browser's, kept in a page's storage, unlike the files of runners and terminals. """
BUSY_TIMEOUT_MS: int = 5000
""" How long a connection waits for another's write, such as an import's, before it fails. """
CHILD_STATES: tuple[str, ...] = ("running", "done", "failed")
""" What a child session of the PC is, as its runner tells it: the hub only shows what it did, never sends it a prompt. """
FILE_BYTES: int = 50_000_000
""" The largest file dropped for a conversation of the server. """
FILES_BYTES: int = 2_000_000_000
""" The most the dropped files take together, past which the hub refuses new ones. """
REFUSED_SUFFIXES: frozenset[str] = frozenset({
	".exe", ".dll", ".msi", ".com", ".scr", ".sys", ".so", ".dylib", ".apk", ".iso", ".dmg", ".img",
})
""" Programs and disk images, which a session cannot read and has no reason to be given. """


# Classes
@dataclass(frozen=True)
class Device:
	id: int
	name: str
	role: str
	issued: float = 0.0
	""" When its current token was issued. """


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
	""" Both as the user picked them, empty for the default of the machine that runs it. """

	def public(self) -> JsonDict:
		""" What a client is told of it. """
		return {
			"id": self.id, "title": self.title, "runner": self.runner, "account": self.account,
			"updated": self.updated, "cwd": self.cwd, "session": self.session, "child": self.child,
			"model": self.model, "effort": self.effort,
		}


class Store:
	""" The hub's database, one file. """

	def __init__(self, path: Path | str, lifetime: float = 0.0) -> None:
		self.path = Path(path)
		self.images = self.path.parent / "images"
		""" Where the pictures pasted with prompts are kept, named by the hub. """
		self.files = self.path.parent / "files"
		""" Where the files dropped for a conversation of the server are kept, each in a folder named by the hub, never served. """
		self.lifetime = lifetime
		""" Seconds a client's token lasts once issued, unless renewed before, 0 for ever. """
		self.db = sqlite3.connect(path, check_same_thread=False, timeout=BUSY_TIMEOUT_MS / 1000)
		self.db.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
		self.db.execute("PRAGMA journal_mode = WAL")

		# A database from before a column gets it, with the value the code gave before
		columns = {row[1] for row in self.db.execute("PRAGMA table_info(devices)")}
		held = {row[1] for row in self.db.execute("PRAGMA table_info(conversations)")}
		self.db.executescript(SCHEMA)
		if columns and "issued" not in columns:
			with self.db:
				self.db.execute("ALTER TABLE devices ADD COLUMN issued REAL NOT NULL DEFAULT 0")
				self.db.execute("UPDATE devices SET issued = created")

		if held and "pinned" not in held:
			with self.db:
				self.db.execute("ALTER TABLE conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0")
		if held and "child" not in held:
			with self.db:
				self.db.execute("ALTER TABLE conversations ADD COLUMN child TEXT NOT NULL DEFAULT ''")
		if held and "model" not in held:
			with self.db:
				self.db.execute("ALTER TABLE conversations ADD COLUMN model TEXT NOT NULL DEFAULT ''")
				self.db.execute("ALTER TABLE conversations ADD COLUMN effort TEXT NOT NULL DEFAULT ''")

	def pair(self, name: str, role: str) -> str:
		""" A new device's token, shown once: only its digest is kept.
		It replaces the token of the device of that name and role, leaving another role's alone. """
		if role not in ROLES:
			raise ValueError(f"role must be one of {ROLES}")
		token = secrets.token_urlsafe(32)
		now = time.time()
		with self.db:
			self.db.execute("UPDATE devices SET revoked = 1 WHERE name = ? AND role = ?", (name, role))
			row = (name, role, digest(token), now, now)
			self.db.execute("INSERT INTO devices (name, role, token, created, issued) VALUES (?, ?, ?, ?, ?)", row)
		return token

	def device(self, token: str) -> Device | None:
		""" The device a token belongs to, None when it is unknown, revoked or, for a client, expired. """
		row = self.db.execute(
			"SELECT id, name, role, issued FROM devices WHERE token = ? AND NOT revoked", (digest(token),),
		).fetchone()
		device = Device(*row) if row else None
		return None if device is None or self.expired(device) else device

	def expired(self, device: Device) -> bool:
		return bool(self.lifetime) and device.role == EXPIRING and device.issued + self.lifetime < time.time()

	def renew(self, device: Device) -> str:
		""" A new token for a device that is not revoked, which replaces its current one at once. """
		token = secrets.token_urlsafe(32)
		with self.db:
			changed = self.db.execute(
				"UPDATE devices SET token = ?, issued = ? WHERE id = ? AND NOT revoked", (digest(token), time.time(), device.id),
			).rowcount
		if not changed:
			raise LookupError(device.id)
		return token

	def devices(self) -> list[tuple[Device, bool]]:
		""" Every device, with whether it was revoked. """
		rows = self.db.execute("SELECT id, name, role, issued, revoked FROM devices ORDER BY id").fetchall()
		return [(Device(row[0], row[1], row[2], row[3]), bool(row[4])) for row in rows]

	def revoke(self, device_id: int) -> bool:
		with self.db:
			return self.db.execute("UPDATE devices SET revoked = 1 WHERE id = ?", (device_id,)).rowcount > 0

	def create(self, title: str = "") -> Conversation:
		conversation = Conversation(str(uuid.uuid4()), title=title.strip(), updated=time.time())
		self.save(conversation)
		return conversation

	def save(self, conversation: Conversation) -> None:
		fields = (
			conversation.title, conversation.runner, conversation.session,
			conversation.account, conversation.updated, conversation.cwd, conversation.pinned, conversation.child,
			conversation.model, conversation.effort,
		)
		with self.db:
			self.db.execute(
				f"INSERT INTO conversations ({COLUMNS}) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?) "
				"ON CONFLICT (id) DO UPDATE SET title = ?, runner = ?, session = ?, account = ?, updated = ?, cwd = ?, pinned = ?, "
				"child = ?, model = ?, effort = ?",
				(conversation.id, *fields, *fields),
			)

	def delete(self, conversation_id: str) -> bool:
		""" Forgets a conversation, its history, the pictures pasted in it and what its turns used,
		and says whether there was one. """
		pictures = [name for event in self.events(conversation_id) for name in cast(list[str], event.get("images") or [])]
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
		return Conversation(*row) if row else None

	def conversations(self) -> list[Conversation]:
		""" The conversations, the last used first. """
		rows = self.db.execute(f"SELECT {COLUMNS} FROM conversations ORDER BY updated DESC").fetchall()
		return [Conversation(*row) for row in rows]

	def add_event(self, conversation_id: str, kind: str, data: JsonDict) -> int:
		""" Keeps what happened in a conversation, and returns its number. """
		with self.db:
			cursor = self.db.execute(
				"INSERT INTO events (conversation, kind, data, at) VALUES (?, ?, ?, ?)",
				(conversation_id, kind, json.dumps(data, ensure_ascii=False), time.time()),
			)
		return cursor.lastrowid or 0

	def add_events(self, conversation_id: str, events: list[tuple[str, JsonDict]]) -> None:
		""" Keeps many events of a conversation at once, by their kind and fields, in one transaction. """
		now = time.time()
		rows = [(conversation_id, kind, json.dumps(data, ensure_ascii=False), now) for kind, data in events]
		with self.db:
			self.db.executemany("INSERT INTO events (conversation, kind, data, at) VALUES (?, ?, ?, ?)", rows)

	def subscribe(self, device_id: int, subscription: JsonDict) -> None:
		""" Keeps where a device's browser receives notifications, as its push manager gives it: endpoint and keys. """
		with self.db:
			self.db.execute(
				"INSERT INTO pushes VALUES (?, ?, ?) ON CONFLICT (endpoint) DO UPDATE SET device = ?, subscription = ?",
				(subscription["endpoint"], device_id, json.dumps(subscription), device_id, json.dumps(subscription)),
			)

	def unsubscribe(self, endpoint: str) -> None:
		with self.db:
			self.db.execute("DELETE FROM pushes WHERE endpoint = ?", (endpoint,))

	def subscriptions(self) -> list[JsonDict]:
		""" Where to notify, for the devices whose token is not revoked. """
		rows = self.db.execute(
			"SELECT pushes.subscription FROM pushes JOIN devices ON devices.id = pushes.device WHERE devices.revoked = 0",
		)
		return [json.loads(row[0]) for row in rows]

	def keep_image(self, media_type: str, data: str) -> str:
		""" Keeps a pasted picture, given in base64, and returns its name. """
		self.images.mkdir(parents=True, exist_ok=True)
		name = f"{uuid.uuid4().hex}.{IMAGE_TYPES[media_type]}"
		(self.images / name).write_bytes(base64.b64decode(data, validate=True))
		return name

	def keep_file(self, name: str, data: bytes) -> Path:
		""" Keeps a file dropped for a conversation of the server, under its own name in a folder of its own,
		and returns its absolute path, which the server's sessions read.

		Raises:
			ValueError: The file is empty, too large, a program, or past what the dropped files may take together.
		"""
		safe = re.sub(r"[^\w.\- ()]+", "_", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")[:120] or "file"
		if not data or len(data) > FILE_BYTES:
			raise ValueError(f"A file must hold between 1 byte and {FILE_BYTES // 1_000_000} MB.")
		if Path(safe).suffix.lower() in REFUSED_SUFFIXES:
			raise ValueError(f"A {Path(safe).suffix} file is not given to a session.")

		used = sum(path.stat().st_size for path in self.files.rglob("*") if path.is_file()) if self.files.exists() else 0
		if used + len(data) > FILES_BYTES:
			raise ValueError("The hub keeps no more dropped files: delete some from its files folder.")

		folder = (self.files / uuid.uuid4().hex).resolve()
		path = folder / safe
		if path.parent != folder:
			raise ValueError(f"Not a file name: {name}")
		folder.mkdir(parents=True)
		path.write_bytes(data)
		return path

	def image(self, name: str) -> Path | None:
		""" The file of a kept picture, None for a name the hub never gave, which keeps a request out of other folders. """
		return self.images / name if IMAGE_NAME.fullmatch(name) and (self.images / name).is_file() else None

	def delete_event(self, event_id: int) -> None:
		with self.db:
			self.db.execute("DELETE FROM events WHERE id = ?", (event_id,))

	def event(self, event_id: int) -> JsonDict | None:
		""" An event by its number, with its conversation, None when there is no such event. """
		row = self.db.execute("SELECT id, conversation, kind, data, at FROM events WHERE id = ?", (event_id,)).fetchone()
		return {"id": row[0], "conversation": row[1], "kind": row[2], "at": row[4], **json.loads(row[3])} if row else None

	def events(self, conversation_id: str, after: int = 0, skip: int = 0) -> list[JsonDict]:
		""" What happened in a conversation after the event numbered `after`, oldest first, leaving out the `skip` first ones. """
		rows = self.db.execute(
			"SELECT id, kind, data, at FROM events WHERE conversation = ? AND id > ? ORDER BY id LIMIT -1 OFFSET ?",
			(conversation_id, after, skip),
		).fetchall()
		return [{"id": row[0], "kind": row[1], "at": row[3], **json.loads(row[2])} for row in rows]

	def add_usage(self, conversation_id: str, runner: str, fields: JsonDict) -> None:
		""" Keeps what a turn used, as `runner.process.usage_of` tells it. """
		numbers = [float(fields.get(name) or 0) if name == "cost" else int(fields.get(name) or 0) for name in USAGE]
		row = (conversation_id, runner, str(fields.get("account") or ""), str(fields.get("model") or ""), *numbers, time.time())
		columns = f"conversation, runner, account, model, {', '.join(USAGE)}, at"
		with self.db:
			self.db.execute(f"INSERT INTO usage ({columns}) VALUES ({', '.join('?' * len(row))})", row)

	def usage(self, since: float) -> JsonDict:
		""" What the turns since `since` used: in all, by day, by conversation with its last context, and by model and account,
		and what the background agents used. """
		days = self.db.execute(
			f"SELECT date(at, 'unixepoch', 'localtime') AS day, {TOTALS} FROM usage WHERE at >= ? GROUP BY day ORDER BY day",
			(since,),
		).fetchall()
		conversations = self.db.execute(
			f"SELECT usage.conversation, COALESCE(conversations.title, ''), {TOTALS}, "
			"(SELECT context FROM usage AS last WHERE last.conversation = usage.conversation ORDER BY last.id DESC LIMIT 1) "
			"FROM usage LEFT JOIN conversations ON conversations.id = usage.conversation WHERE usage.at >= ? "
			"GROUP BY usage.conversation ORDER BY SUM(usage.cache_read) + SUM(usage.cache_write) + SUM(usage.input) DESC",
			(since,),
		).fetchall()
		models = self.db.execute(
			f"SELECT model, account, runner, {TOTALS} FROM usage WHERE at >= ? "
			"GROUP BY model, account, runner ORDER BY SUM(cost) DESC",
			(since,),
		).fetchall()
		return {
			"total": counted(TOTAL_NAMES, self.db.execute(f"SELECT {TOTALS} FROM usage WHERE at >= ?", (since,)).fetchone()),
			"days": [{"day": row[0], **counted(TOTAL_NAMES, row[1:])} for row in days],
			"conversations": [
				{"id": row[0], "title": row[1], **counted(TOTAL_NAMES, row[2:-1]), "context": row[-1] or 0} for row in conversations
			],
			"models": [
				{"model": row[0], "account": row[1], "runner": row[2], **counted(TOTAL_NAMES, row[3:])} for row in models
			],
			"agents": self.agent_usage(since),
		}

	def set_agents(self, agents: list[JsonDict]) -> None:
		""" Keeps what each background agent used, as the PC's log tells it: an agent told again takes its latest totals. """
		rows = [(*(agent[name] for name in AGENT_COLUMNS),) for agent in agents]
		with self.db:
			self.db.executemany(
				f"INSERT OR REPLACE INTO agents ({', '.join(AGENT_COLUMNS)}) VALUES ({', '.join('?' * len(AGENT_COLUMNS))})", rows,
			)

	def agent_usage(self, since: float) -> JsonDict:
		""" What the background agents that stopped since `since` used: in all, by day, by model, by conversation or child session. """
		order = "ORDER BY SUM(agents.cache_read) + SUM(agents.cache_write) + SUM(agents.input) DESC"
		days = self.db.execute(
			f"SELECT date(at, 'unixepoch', 'localtime') AS day, {AGENT_TOTALS} FROM agents WHERE at >= ? GROUP BY day ORDER BY day",
			(since,),
		).fetchall()
		models = self.db.execute(
			f"SELECT model, {AGENT_TOTALS} FROM agents WHERE at >= ? GROUP BY model {order}", (since,),
		).fetchall()
		sessions = self.db.execute(
			"SELECT agents.session, COALESCE(MAX(conversations.id), ''), COALESCE(MAX(conversations.title), "
			"(SELECT description FROM agents AS child WHERE child.agent = agents.session), ''), "
			f"{AGENT_TOTALS} FROM agents LEFT JOIN conversations ON conversations.session = agents.session "
			f"WHERE agents.at >= ? GROUP BY agents.session {order}",
			(since,),
		).fetchall()
		return {
			"total": counted(AGENT_NAMES, self.db.execute(f"SELECT {AGENT_TOTALS} FROM agents WHERE at >= ?", (since,)).fetchone()),
			"days": [{"day": row[0], **counted(AGENT_NAMES, row[1:])} for row in days],
			"models": [{"model": row[0], **counted(AGENT_NAMES, row[1:])} for row in models],
			"conversations": [
				{"session": row[0], "id": row[1], "title": row[2], **counted(AGENT_NAMES, row[3:])} for row in sessions
			],
		}

	def handoff(self, conversation_id: str) -> str:
		""" What a session that takes the conversation over without resuming it is told: its last prompts and replies. """
		return handoff([
			(role_of(event["kind"]), str(event["text"]))
			for event in self.events(conversation_id) if event["kind"] in ("prompt", "reply") and event.get("text")
		])


# Functions
def counted(names: tuple[str, ...], row: tuple[object, ...]) -> JsonDict:
	""" The sums of a row of totals under their names, a sum over nothing being 0.

	>>> counted(("agents", "turns"), (2, None))
	{'agents': 2, 'turns': 0}
	"""
	return {name: value or 0 for name, value in zip(names, row, strict=True)}


def digest(token: str) -> str:
	""" What is kept of a token: its SHA-256, enough for a random token of 256 bits. """
	return hashlib.sha256(token.encode()).hexdigest()


def role_of(kind: str) -> str:
	return "User" if kind == "prompt" else "Claire"

