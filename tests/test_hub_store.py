""" The hub's store: the devices it pairs, the tokens that expire and the databases of before it opens. """
# Imports
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import ears
from stouputils.typing import JsonDict

from clairechan.hub.server import create_app
from clairechan.hub.store import Conversation, Store, digest
from clairechan.hub_protocol import to_hub


# Functions
def test_pairing_a_device_again_revokes_its_former_token(store: Store) -> None:
	former, terminal, runner_token = store.pair("phone", "client"), store.pair("pc", "terminal"), store.pair("pc", "runner")
	again = store.pair("phone", "client")
	assert store.device(former) is None
	same_name = store.pair("pc", "client")
	assert all(store.device(token) is not None for token in (again, terminal, runner_token, same_name))


def test_a_clients_token_expires_unless_renewed_and_may_be_revoked_by_the_client_itself(
	store: Store, monkeypatch: pytest.MonkeyPatch,
) -> None:
	store.lifetime = 10 * 86400
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	now = time.time()
	monkeypatch.setattr(time, "time", lambda: now + 2 * 86400)
	with TestClient(create_app(store, ["127.0.0.0/8"], ears), client=("127.0.0.1", 50000)) as client:
		with client.websocket_connect(f"/ws/client?token={phone}") as socket:
			assert socket.receive_json()["renew"] is True
		renewed = client.post("/api/token", headers={"Authorization": f"Bearer {phone}"}).json()
		assert store.device(phone) is None
		assert renewed["expires"] == pytest.approx(now + 12 * 86400)
		with client.websocket_connect(f"/ws/client?token={renewed['token']}") as socket:
			assert socket.receive_json()["renew"] is False

		monkeypatch.setattr(time, "time", lambda: now + 11 * 86400)
		assert store.device(renewed["token"]) is not None
		assert store.device(pc) is not None, "a runner's token does not expire"
		monkeypatch.setattr(time, "time", lambda: now + 30 * 86400)
		assert store.device(renewed["token"]) is None
		assert client.post("/api/token", headers={"Authorization": f"Bearer {renewed['token']}"}).status_code == 401

		other = store.pair("tablet", "client")
		assert client.delete("/api/token", headers={"Authorization": f"Bearer {other}"}).status_code == 204
		assert store.device(other) is None


def test_a_database_of_before_keeps_its_tokens_issued_when_they_were_created(tmp_path: Path) -> None:
	path = tmp_path / "hub.db"
	old = sqlite3.connect(path)
	old.execute(
		"CREATE TABLE devices (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, token TEXT NOT NULL UNIQUE, "
		"created REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)",
	)
	old.execute("INSERT INTO devices (name, role, token, created) VALUES ('phone', 'client', ?, ?)", (digest("t"), time.time()))
	old.commit()
	old.close()
	store = Store(path, lifetime=86400)
	with closing(store.db):
		assert store.device("t") is not None
		assert store.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_database_of_before_gets_the_model_and_effort_of_its_conversations_left_to_the_default(tmp_path: Path) -> None:
	path = tmp_path / "hub.db"
	old = sqlite3.connect(path)
	old.execute(
		"CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, runner TEXT NOT NULL, session TEXT NOT NULL, "
		"account TEXT NOT NULL, updated REAL NOT NULL, cwd TEXT NOT NULL DEFAULT '', pinned INTEGER NOT NULL DEFAULT 0, "
		"child TEXT NOT NULL DEFAULT '')",
	)
	old.execute("INSERT INTO conversations (id, title, runner, session, account, updated) VALUES ('c1', 'Menu', 'pc', '', '', 1)")
	old.commit()
	old.close()
	store = Store(path)
	with closing(store.db):
		assert [(entry.title, entry.model, entry.effort) for entry in store.conversations()] == [("Menu", "", "")]


def test_the_hub_sums_what_the_background_agents_used_by_day_model_and_conversation(store: Store) -> None:
	store.save(Conversation(id="c1", title="Missions", session="s1"))
	used: JsonDict = {
		"description": "Review", "model": "claude-opus-5-5", "turns": 3, "peak_context": 900, "input": 5, "output": 7,
		"cache_read": 100, "cache_write": 20, "at": time.time(),
	}
	store.set_agents(msgspec.convert([
		{"agent": "a1", "session": "s1"} | used,
		{"agent": "a2", "session": "s1"} | used | {"model": "claude-sonnet-5-5", "peak_context": 2000},
		{"agent": "k1", "session": "k1"} | used | {"description": "Skills pack"},
	], list[to_hub.Agent]))
	store.set_agents(msgspec.convert([{"agent": "a1", "session": "s1"} | used | {"turns": 4}], list[to_hub.Agent]))
	agents: JsonDict = store.usage(0)["agents"]
	assert agents["total"] == {
		"agents": 3, "turns": 10, "peak_context": 2000, "input": 15, "output": 21, "cache_read": 300, "cache_write": 60,
	}
	assert [(row["model"], row["agents"], row["turns"]) for row in agents["models"]] == [
		("claude-opus-5-5", 2, 7), ("claude-sonnet-5-5", 1, 3),
	]
	assert [(row["session"], row["id"], row["title"], row["agents"]) for row in agents["conversations"]] == [
		("s1", "c1", "Missions", 2), ("k1", "", "Skills pack", 1),
	]
	assert [row["agents"] for row in agents["days"]] == [3]
	assert store.usage(time.time() + 10)["agents"]["total"]["agents"] == 0

