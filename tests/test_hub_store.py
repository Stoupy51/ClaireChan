""" The hub's store: the devices it pairs, the tokens that expire and the databases of before it opens. """
# Imports
import sqlite3
import time
from contextlib import closing
from pathlib import Path

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import ears, receive_until, runner
from stouputils.typing import JsonDict

from clairechan.hub import clients, security
from clairechan.hub.server import create_app
from clairechan.hub.store import Conversation, Device, Store, devices, digest
from clairechan.hub_protocol import to_hub

# Constants
STEPS_DONE: list[tuple[str, ...]] = [
	(
		"CREATE TABLE events (id INTEGER PRIMARY KEY, conversation TEXT NOT NULL, "
		"kind TEXT NOT NULL, data TEXT NOT NULL, at REAL NOT NULL)",
		"CREATE INDEX events_by_conversation ON events (conversation, id)",
		"CREATE TABLE devices (id INTEGER PRIMARY KEY, name TEXT NOT NULL, role TEXT NOT NULL, token TEXT NOT NULL UNIQUE, "
		"created REAL NOT NULL, revoked INTEGER NOT NULL DEFAULT 0)",
		"CREATE TABLE conversations (id TEXT PRIMARY KEY, title TEXT NOT NULL, runner TEXT NOT NULL, session TEXT NOT NULL, "
		"account TEXT NOT NULL, updated REAL NOT NULL, cwd TEXT NOT NULL DEFAULT '')",
	),
	("ALTER TABLE devices ADD COLUMN issued REAL NOT NULL DEFAULT 0",),
	("ALTER TABLE conversations ADD COLUMN pinned INTEGER NOT NULL DEFAULT 0",),
]
""" What a database holds at each version of the schema, from the oldest: its tables, then what each step added to them. """


# Classes
class Clock:
	""" The time the hub's modules read, which a test moves without freezing the clock of the threads around it. """

	def __init__(self, now: float) -> None:
		self.now = now

	def time(self) -> float:
		return self.now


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
	clock = Clock(now + 2 * 86400)
	for module in (devices, clients, security):
		monkeypatch.setattr(module, "time", clock)
	with TestClient(create_app(store, ["127.0.0.0/8"], ears), client=("127.0.0.1", 50000)) as client:
		with client.websocket_connect(f"/ws/client?token={phone}") as socket:
			assert socket.receive_json()["renew"] is True
		renewed = client.post("/api/token", headers={"Authorization": f"Bearer {phone}"}).json()
		assert store.device(phone) is None
		assert renewed["expires"] == pytest.approx(now + 12 * 86400)
		with client.websocket_connect(f"/ws/client?token={renewed['token']}") as socket:
			assert socket.receive_json()["renew"] is False

		clock.now = now + 11 * 86400
		assert store.device(renewed["token"]) is not None
		assert store.device(pc) is not None, "a runner's token does not expire"
		clock.now = now + 30 * 86400
		assert store.device(renewed["token"]) is None
		assert client.post("/api/token", headers={"Authorization": f"Bearer {renewed['token']}"}).status_code == 401

		other = store.pair("tablet", "client")
		assert client.delete("/api/token", headers={"Authorization": f"Bearer {other}"}).status_code == 204
		assert store.device(other) is None


@pytest.mark.parametrize(("steps", "stored"), [((0,), 0), ((0, 2), 0), ((0, 1), 1)])
def test_a_database_of_an_earlier_version_is_brought_to_the_last_with_its_values(
	tmp_path: Path, steps: tuple[int, ...], stored: int,
) -> None:
	""" A database of before the numbering stores 0 whatever its shape, even one that gained a column before an older one:
	it gets the columns it lacks. """
	path = tmp_path / "hub.db"
	created, issued = time.time() - 20, time.time() - 10
	old = sqlite3.connect(path)
	for step in steps:
		for statement in STEPS_DONE[step]:
			old.execute(statement)
	old.execute("INSERT INTO devices (name, role, token, created) VALUES ('phone', 'client', ?, ?)", (digest("t"), created))
	old.execute("INSERT INTO conversations (id, title, runner, session, account, updated) VALUES ('c1', 'Menu', 'pc', 's', 'a', 1)")
	if 1 in steps:
		old.execute("UPDATE devices SET issued = ?", (issued,))
	old.execute(f"PRAGMA user_version = {stored}")
	old.commit()
	old.close()

	store = Store(path, lifetime=86400)
	with closing(store.db), closing(Store(tmp_path / "fresh.db").db) as fresh:
		assert store.device("t") == Device(id=1, name="phone", role="client", issued=issued if 1 in steps else created)
		assert store.conversations() == [Conversation(id="c1", title="Menu", runner="pc", session="s", account="a", updated=1.0)]
		assert store.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
		assert store.db.execute("PRAGMA user_version").fetchone()[0] == fresh.execute("PRAGMA user_version").fetchone()[0] > 0


def test_a_migrated_database_has_the_schema_of_a_new_one(tmp_path: Path) -> None:
	old = sqlite3.connect(tmp_path / "old.db")
	for statement in STEPS_DONE[0]:
		old.execute(statement)
	old.commit()
	old.close()

	with closing(Store(tmp_path / "old.db").db) as migrated, closing(Store(tmp_path / "new.db").db) as new:
		assert structure(migrated) == structure(new)


def test_search_reaches_an_earlier_turn_and_forgets_deleted_messages(store: Store, client: TestClient) -> None:
	headers = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	conversation = store.create("Project").id
	path = f"/api/conversations/{conversation}/events"
	first = store.add_event(conversation, "prompt", {"text": "Résumé du projet"})
	store.add_events(conversation, [("prompt", {"text": "Next"}), ("reply", {"text": "Done"})] * 16)
	assert client.get("/api/search?q=resume").status_code == 401
	query = "/api/search?q=resume%20proj"
	assert client.get(query, headers=headers).json() == [{"conversation": conversation, "id": first, "excerpt": "Résumé du projet"}]

	recent = client.get(path + "?recent=1", headers=headers)
	assert recent.headers["X-Earlier"] == "1"
	assert recent.json()[0]["kind"] == "prompt" and recent.json()[0]["id"] > first
	before = recent.json()[0]["id"]
	previous = client.get(f"{path}?recent=1&before={before}", headers=headers)
	assert previous.headers["X-Earlier"] == "0"
	assert previous.json() + recent.json() == store.events(conversation)
	assert client.get(f"{path}?recent=1&through={first}", headers=headers).json()[0]["id"] == first
	store.delete_event(first)
	assert client.get(query, headers=headers).json() == []


def test_events_and_push_subscriptions_written_before_read_the_same_and_keep_their_accents(store: Store) -> None:
	store.save(Conversation(id="c1"))
	store.pair("phone", "client")
	with store.db:
		store.db.execute(
			"INSERT INTO events (conversation, kind, data, at) VALUES ('c1', 'reply', ?, 3)", ('{"text": "Voilà, été"}',),
		)
		store.db.execute(
			"INSERT INTO pushes (endpoint, device, subscription) VALUES ('https://push.example/1', 1, ?)",
			('{"endpoint": "https://push.example/1", "keys": {"auth": "a"}}',),
		)
	assert store.events("c1") == [{"id": 1, "kind": "reply", "at": 3.0, "text": "Voilà, été"}]
	assert store.subscriptions() == [{"endpoint": "https://push.example/1", "keys": {"auth": "a"}}]

	number = store.add_event("c1", "reply", {"text": "Voilà"})
	assert store.db.execute("SELECT data FROM events WHERE id = ?", (number,)).fetchone()["data"] == '{"text":"Voilà"}'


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
	sol = used | {"agent": "k1:gpt-6.2-sol", "session": "k1", "model": "gpt-6.2-sol"}
	store.set_agents(msgspec.convert([sol], list[to_hub.Agent]))
	total = store.usage(0)["agents"]["total"]
	assert (total["agents"], total["turns"], total["input"]) == (3, 13, 20)
	assert store.usage(time.time() + 10)["agents"]["total"]["agents"] == 0


def structure(db: sqlite3.Connection) -> dict[str, list[tuple[object, ...]]]:
	""" The columns of each table of a database, and its indexes. """
	names = [row["name"] for row in db.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]
	columns = {name: [tuple(row) for row in db.execute(f"PRAGMA table_info({name})")] for name in names}
	indexes = db.execute("SELECT name FROM sqlite_master WHERE type = 'index' ORDER BY name")
	return columns | {"indexes": [tuple(row) for row in indexes]}


def test_provider_transfer_keeps_early_messages_tool_results_and_pictures(store: Store) -> None:
	conversation = store.create("Transfer")
	name = store.keep_image("image/png", "YWJj")
	store.add_event(conversation.id, "prompt", {"text": "a" * 2000, "images": [name]})
	for i in range(25):
		store.add_event(conversation.id, "result", {"text": f"result {i}"})

	history, images = store.handoff(conversation.id, pictures=True)
	assert history.index("a" * 2000) < history.index("result 0") < history.index("result 24")
	assert [image.data for image in images] == ["YWJj"]


def test_reasoning_reaches_the_phone_and_stays_in_the_thread_but_not_in_the_history_handed_over(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Lance les tests."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "thought", "text": "I should run them."}})
		assert receive_until(user, "event", "thought")["text"] == "I should run them."

	assert [event["kind"] for event in store.events(conversation)] == ["prompt", "thought"]
	assert "I should run them." not in store.handoff(conversation, pictures=False)[0]


def test_a_clear_cuts_the_history_handed_over_to_what_came_after_it(store: Store) -> None:
	conversation = store.create("Clear")
	store.add_event(conversation.id, "prompt", {"text": "Refais le menu."})
	store.add_event(conversation.id, "reply", {"text": "Refait."})
	store.add_event(conversation.id, "cleared", {})
	store.add_event(conversation.id, "prompt", {"text": "Et le pied ?"})

	history, _images = store.handoff(conversation.id, pictures=False)
	assert "Et le pied ?" in history
	assert "Refais le menu." not in history

