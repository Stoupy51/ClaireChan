""" The hub's SQLite file, its schema and the steps that bring a database of an earlier version to it. """
# Imports
import sqlite3
from pathlib import Path

# Constants
SCHEMA: str = """
CREATE TABLE IF NOT EXISTS devices (
	id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, token TEXT NOT NULL UNIQUE,
	created REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0, issued REAL NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS conversations (
	id TEXT PRIMARY KEY, title TEXT NOT NULL, runner TEXT NOT NULL, session TEXT NOT NULL,
	account TEXT NOT NULL, updated REAL NOT NULL, cwd TEXT NOT NULL DEFAULT '', pinned INTEGER NOT NULL DEFAULT 0,
	child TEXT NOT NULL DEFAULT '', model TEXT NOT NULL DEFAULT '', effort TEXT NOT NULL DEFAULT '', reviewer TEXT NOT NULL DEFAULT ''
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
IDEA_COLUMNS: str = (
	"'id', id, 'parent', parent, 'title', title, 'collapsed', json(iif(collapsed, 'true', 'false')), 'color', color, "
	"'shape', shape, 'side', side, 'note', note, 'image', image, 'width', width"
)
""" An idea of the table that had a column per field, as the arguments of `json_object`. """
STEPS: list[tuple[str, ...]] = [
	("ALTER TABLE devices ADD COLUMN issued REAL NOT NULL DEFAULT 0", "UPDATE devices SET issued = created"),
	("ALTER TABLE conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0",),
	("ALTER TABLE conversations ADD COLUMN child TEXT NOT NULL DEFAULT ''",),
	(
		"ALTER TABLE conversations ADD COLUMN model TEXT NOT NULL DEFAULT ''",
		"ALTER TABLE conversations ADD COLUMN effort TEXT NOT NULL DEFAULT ''",
	),
	("ALTER TABLE conversations ADD COLUMN reviewer TEXT NOT NULL DEFAULT ''",),
	(
		"CREATE VIRTUAL TABLE messages USING fts5(body, tokenize='unicode61 remove_diacritics 2')",
		"INSERT INTO messages(rowid, body) SELECT id, json_extract(data, '$.text') FROM events WHERE kind IN ('prompt','reply')",
		"CREATE TRIGGER index_message AFTER INSERT ON events WHEN new.kind IN ('prompt','reply') BEGIN "
		"INSERT INTO messages(rowid, body) VALUES(new.id, json_extract(new.data, '$.text')); END",
		"CREATE TRIGGER forget_message AFTER DELETE ON events WHEN old.kind IN ('prompt','reply') BEGIN "
		"DELETE FROM messages WHERE rowid = old.id; END",
		"CREATE INDEX turns ON events(conversation, id) WHERE kind IN ('prompt','reply')",
	),
	(
		"CREATE TABLE maps (id TEXT PRIMARY KEY, revision INTEGER NOT NULL, updated REAL NOT NULL)",
		"CREATE TABLE ideas ("
		"map TEXT NOT NULL, id TEXT NOT NULL, parent TEXT NOT NULL, rank INTEGER NOT NULL, title TEXT NOT NULL, "
		"collapsed INTEGER NOT NULL, color TEXT NOT NULL, shape TEXT NOT NULL, side TEXT NOT NULL, note TEXT NOT NULL, "
		"image TEXT NOT NULL, width INTEGER NOT NULL, PRIMARY KEY (map, id))",
	),
	(
		"CREATE TABLE map_starts (map TEXT PRIMARY KEY, revision INTEGER NOT NULL, at REAL NOT NULL, ideas TEXT NOT NULL)",
		"CREATE TABLE map_changes ("
		"map TEXT NOT NULL, revision INTEGER NOT NULL, at REAL NOT NULL, device TEXT NOT NULL, changes TEXT NOT NULL, "
		"PRIMARY KEY (map, revision))",
		# A map made before the history starts it as it is now
		"INSERT INTO map_starts SELECT maps.id, maps.revision, maps.updated, ("
		f"SELECT json_group_array(json_object({IDEA_COLUMNS}) ORDER BY rank) "
		"FROM ideas WHERE ideas.map = maps.id) FROM maps",
	),
	("ALTER TABLE maps ADD COLUMN deleted REAL NOT NULL DEFAULT 0",),
	("ALTER TABLE conversations ADD COLUMN autocompact INTEGER NOT NULL DEFAULT 0",),
	("ALTER TABLE conversations ADD COLUMN advisor TEXT NOT NULL DEFAULT ''",),
	("ALTER TABLE conversations ADD COLUMN resume_at INTEGER NOT NULL DEFAULT 0",),
	(
		"CREATE TABLE whole_ideas (map TEXT NOT NULL, rank INTEGER NOT NULL, data TEXT NOT NULL, PRIMARY KEY (map, rank))",
		f"INSERT INTO whole_ideas SELECT map, rank, json_object({IDEA_COLUMNS}) FROM ideas",
		"DROP TABLE ideas",
		"ALTER TABLE whole_ideas RENAME TO ideas",
		"ALTER TABLE map_changes ADD COLUMN batch TEXT NOT NULL DEFAULT ''",
		"CREATE INDEX map_batches ON map_changes (map, batch)",
	),
	(
		"CREATE TABLE works (conversation TEXT PRIMARY KEY, map TEXT NOT NULL, idea TEXT NOT NULL, at REAL NOT NULL)",
		"CREATE INDEX moments ON events (at) WHERE kind IN ('prompt', 'asked', 'reply', 'failed', 'died')",
	),
	("CREATE TABLE dismissed (conversation TEXT PRIMARY KEY, at REAL NOT NULL)",),
	("ALTER TABLE conversations ADD COLUMN account_picked INTEGER NOT NULL DEFAULT 0",),
]
""" The statements that bring the schema from a version to the next, one transaction each, `PRAGMA user_version` being the number
of those a database went through. A fresh database starts with the columns in `SCHEMA` and applies the remaining steps. """
STEP_COLUMNS: tuple[tuple[str, str], ...] = (
	("devices", "issued"), ("conversations", "pinned"), ("conversations", "child"), ("conversations", "model"),
	("conversations", "reviewer"),
)
""" The table and the column each step adds, which tell whether a database made before the numbering went through it. """
BUSY_TIMEOUT_MS: int = 5000
""" How long a connection waits for another's write, such as an import's, before it fails. """
SYNCHRONOUS: str = "FULL"
""" SQLite's `PRAGMA synchronous`: how often a commit waits for the disk. The tests turn it `OFF`, each of the ~12 commits of a
new database costing a flush otherwise. """


# Classes
class Database:
	""" The hub's database, one file. """

	path: Path
	db: sqlite3.Connection

	def __init__(self, path: Path | str) -> None:
		self.path = Path(path)
		self.db = sqlite3.connect(path, check_same_thread=False, timeout=BUSY_TIMEOUT_MS / 1000)
		self.db.row_factory = sqlite3.Row
		self.db.execute(f"PRAGMA busy_timeout = {BUSY_TIMEOUT_MS}")
		self.db.execute("PRAGMA journal_mode = WAL")
		self.db.execute(f"PRAGMA synchronous = {SYNCHRONOUS}")
		self.migrate()

	def migrate(self) -> None:
		""" Brings the database to the last version: makes it when it is new, gives one made before the numbering the columns
		it lacks, whatever the order it gained the others in, then applies the steps a numbered one lacks. """
		version: int = self.db.execute("PRAGMA user_version").fetchone()["user_version"]
		if version == 0:
			self.db.executescript(SCHEMA)
			for number, (table, column) in enumerate(STEP_COLUMNS):
				if column not in {row["name"] for row in self.db.execute(f"PRAGMA table_info({table})")}:
					self.step(number, 0)
			version = len(STEP_COLUMNS)
			self.db.execute(f"PRAGMA user_version = {version}")

		for number in range(version, len(STEPS)):
			self.step(number, number + 1)

	def step(self, number: int, version: int) -> None:
		""" Runs a step, then stores `version` as `PRAGMA user_version`, in one transaction. A database made before the numbering
		stays at 0 until it has all its columns, so that one stopped halfway goes on the same way. """
		with self.db:
			self.db.execute("BEGIN")
			for statement in STEPS[number]:
				self.db.execute(statement)
			self.db.execute(f"PRAGMA user_version = {version}")

