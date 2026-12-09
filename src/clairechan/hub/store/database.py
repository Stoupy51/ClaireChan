""" The hub's SQLite file and its schema. """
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
BUSY_TIMEOUT_MS: int = 5000
""" How long a connection waits for another's write, such as an import's, before it fails. """


# Classes
class Database:
	""" The hub's database, one file. """

	path: Path
	db: sqlite3.Connection

	def __init__(self, path: Path | str) -> None:
		self.path = Path(path)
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

