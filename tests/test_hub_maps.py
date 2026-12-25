""" The hub's mind maps: a MindMeister export imported whole, the changes of a page told to the others, their history,
and the MCP tools the sessions reach through their runner. """
# Imports
import asyncio
import json
import socket
import sqlite3
import threading
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from itertools import chain
from pathlib import Path

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner, send
from stouputils.typing import JsonDict

from clairechan.conversations.accounts import Account, Pool
from clairechan.hub.maps import mindmeister
from clairechan.hub.store import Store
from clairechan.hub.store.database import SCHEMA, STEP_COLUMNS, STEPS
from clairechan.hub.store.maps import Add, Attachment, Edit, Idea, MindMap, Move, Remove, Tree
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import Socket
from clairechan.hub_protocol.mcp_relay import Relay
from clairechan.runner.client import Runner

# Constants
EXPORT: bytes = json.dumps({
	"map": {"id": 1, "title": "TODO"},
	"ideas": [
		{"id": 4, "parentId": 2, "rank": 1, "title": "Buy a suitcase", "isCollapsed": False},
		{"id": 3, "parentId": 1, "rank": 2, "title": "Switch 2.0", "isCollapsed": True},
		{"id": 1, "parentId": None, "rank": 1, "title": "TODO", "isCollapsed": False},
		{"id": 2, "parentId": 1, "rank": 1, "title": "Priority 1\rJapan", "isCollapsed": False},
		{"id": 5, "parentId": 3, "rank": 1, "title": "Maps", "isCollapsed": False},
	],
	"connections": [],
}).encode()
""" A MindMeister export of the shape the connector gives, its ideas out of order as nothing says they come sorted. """


# Classes
class Result(msgspec.Struct, frozen=True, rename="camel"):
	""" The `result` of an answer of the MCP server, to `tools/list` or `tools/call`. """
	tools: list[dict[str, object]] = []
	content: list[dict[str, str]] = []
	is_error: bool = False


# Functions
def headers(store: Store, role: str = "client") -> dict[str, str]:
	return {"Authorization": f"Bearer {store.pair(role, role)}"}


def test_an_export_keeps_its_tree_order_collapsed_branches_and_line_breaks(client: TestClient, store: Store) -> None:
	auth = headers(store)
	map_id = client.post("/api/maps/import", content=EXPORT, headers=auth).json()["id"]

	ideas = client.get(f"/api/maps/{map_id}", headers=auth).json()["ideas"]
	assert [(idea["id"], idea.get("parent", ""), idea["title"]) for idea in ideas] == [
		("1", "", "TODO"), ("2", "1", "Priority 1\nJapan"), ("4", "2", "Buy a suitcase"), ("3", "1", "Switch 2.0"), ("5", "3", "Maps"),
	]
	assert [idea["id"] for idea in ideas if idea.get("collapsed")] == ["3"]
	assert [idea.get("color") for idea in ideas if idea.get("parent") == "1"] == ["blue", "purple"]
	assert client.get("/api/maps", headers=auth).json()[0] | {"updated": 0} == {
		"id": map_id, "title": "TODO", "revision": 0, "updated": 0, "ideas": 5, "deleted": 0,
	}


def test_pages_reading_a_map_at_the_same_time_all_get_it(client: TestClient, store: Store) -> None:
	auth = headers(store)
	map_id = client.post("/api/maps/import", content=EXPORT, headers=auth).json()["id"]

	def ideas(_page: int) -> int:
		return len(client.get(f"/api/maps/{map_id}", headers=auth).json()["ideas"])

	with ThreadPoolExecutor(16) as pages:
		assert set(pages.map(ideas, range(400))) == {5}


def test_a_sketch_holds_what_draws_the_map_and_nothing_of_what_was_written_beside_it(client: TestClient, store: Store) -> None:
	auth = headers(store)
	map_id = client.post("/api/maps/import", content=EXPORT, headers=auth).json()["id"]
	client.post(f"/api/maps/{map_id}/changes", json={"changes": [
		{"op": "edit", "id": "1", "theme": "night"},
		{"op": "edit", "id": "4", "note": "A long note", "task": "todo", "links": [{"to": "5"}]},
	]}, headers=auth)

	assert client.get(f"/api/maps/{map_id}/sketch", headers=auth).json() == {"id": map_id, "revision": 1, "ideas": [
		{"id": "0", "title": "TODO", "theme": "night"},
		{"id": "1", "parent": "0", "title": "Priority 1\nJapan", "color": "blue"},
		{"id": "2", "parent": "1", "title": "Buy a suitcase", "task": "todo"},
		{"id": "3", "parent": "0", "title": "Switch 2.0", "collapsed": True, "color": "purple"},
		{"id": "4", "parent": "3", "title": "Maps"},
	]}
	assert client.get("/api/maps/none/sketch", headers=auth).status_code == 404


def test_a_change_reaches_every_page_and_one_that_cannot_be_made_keeps_none(client: TestClient, store: Store) -> None:
	auth = headers(store)
	map_id = client.post("/api/maps/import", content=EXPORT, headers=auth).json()["id"]
	with client.websocket_connect(f"/ws/client?token={store.pair('laptop', 'client')}") as other:
		receive_until(other, "hello")
		batch = {"batch": "b1", "changes": [
			{"op": "add", "idea": {"id": "n1", "parent": "5", "title": "Greenfield"}},
			{"op": "edit", "id": "3", "collapsed": False},
		]}
		assert client.post(f"/api/maps/{map_id}/changes", json=batch, headers=auth).json() == {"revision": 1}
		told = receive_until(other, "map_changed")

	assert (told["batch"], told["revision"], [change["op"] for change in told["changes"]]) == ("b1", 1, ["add", "edit"])
	into_itself = {"changes": [{"op": "remove", "id": "4"}, {"op": "move", "id": "3", "parent": "n1"}]}
	answer = client.post(f"/api/maps/{map_id}/changes", json=into_itself, headers=auth)
	assert answer.status_code == 409
	ideas = client.get(f"/api/maps/{map_id}", headers=auth).json()["ideas"]
	assert [idea["id"] for idea in ideas] == ["1", "2", "4", "3", "5", "n1"]


def test_a_branch_of_the_root_takes_the_least_used_color_and_moves_recolor_no_other() -> None:
	tree = Tree.of([Idea(id="r"), Idea(id="a", parent="r", color="blue"), Idea(id="b", parent="r", color="purple")])
	tree.apply(Add(idea=Idea(id="c", parent="r")))
	tree.apply(Move(id="a", parent="c"))
	tree.apply(Add(idea=Idea(id="d", parent="r"), index=0))
	tree.apply(Edit(id="b", title="Renamed"))
	tree.apply(Remove(id="c"))

	assert [(idea.id, idea.color) for idea in tree.ordered()] == [("r", ""), ("d", "blue"), ("b", "purple")]


def test_an_export_of_another_shape_is_refused() -> None:
	with pytest.raises(msgspec.ValidationError):
		mindmeister.ideas_of(b'{"ideas": [{"id": "x"}]}')


def test_a_map_reads_as_it_was_at_each_revision_of_its_history(client: TestClient, store: Store) -> None:
	auth = headers(store)
	map_id = client.post("/api/maps/import", content=EXPORT, headers=auth).json()["id"]
	for changes in ([{"op": "edit", "id": "4", "title": "Buy two suitcases"}], [{"op": "remove", "id": "2"}]):
		client.post(f"/api/maps/{map_id}/changes", json={"changes": changes}, headers=auth)

	history = client.get(f"/api/maps/{map_id}/history", headers=auth).json()
	assert [(version["revision"], version["device"], version["changes"]) for version in history] == [
		(0, "", 0), (1, "client", 1), (2, "client", 1),
	]
	titles = [idea["title"] for idea in client.get(f"/api/maps/{map_id}?revision=1", headers=auth).json()["ideas"]]
	assert titles == ["TODO", "Priority 1\nJapan", "Buy two suitcases", "Switch 2.0", "Maps"]
	assert client.get(f"/api/maps/{map_id}?revision=3", headers=auth).status_code == 404


def test_a_deleted_map_waits_in_the_bin_until_restored_or_forgotten_after_30_days(client: TestClient, store: Store) -> None:
	auth = headers(store)
	kept, old = (client.post("/api/maps", json={"title": title}, headers=auth).json()["id"] for title in ("Kept", "Old"))
	client.delete(f"/api/maps/{kept}", headers=auth)
	binned = {entry["id"]: entry["deleted"] for entry in client.get("/api/maps", headers=auth).json()}
	assert binned[kept] > 0
	assert binned[old] == 0

	client.post(f"/api/maps/{kept}/restore", headers=auth)
	client.delete(f"/api/maps/{old}", headers=auth)
	with store.db:
		store.db.execute("UPDATE maps SET deleted = 1 WHERE id = ?", (old,))
	client.delete(f"/api/maps/{kept}", headers=auth)
	assert [entry["id"] for entry in client.get("/api/maps", headers=auth).json()] == [kept]


def test_a_map_made_before_the_history_starts_it_as_it_is(tmp_path: Path) -> None:
	history = next(number for number, step in enumerate(STEPS) if "map_starts" in step[0])
	with closing(sqlite3.connect(tmp_path / "hub.db")) as db, db:
		db.executescript(SCHEMA)
		for statement in chain.from_iterable(STEPS[len(STEP_COLUMNS):history]):
			db.execute(statement)
		db.execute("INSERT INTO maps VALUES ('m', 4, 1.0)")
		db.execute("INSERT INTO ideas VALUES ('m', 'r', '', 0, 'TODO', 0, '', '', '', '', '', 0)")
		db.execute("INSERT INTO ideas VALUES ('m', 'a', 'r', 1, ?, 1, 'blue', '', 'left', 'Why', '', 200)", ("Two\nlines",))
		db.execute(f"PRAGMA user_version = {history}")

	branch = Idea(id="a", parent="r", title="Two\nlines", collapsed=True, color="blue", side="left", note="Why", width=200)
	kept = MindMap(id="m", revision=4, ideas=[Idea(id="r", title="TODO"), branch])
	migrated = Store(tmp_path / "hub.db")
	assert migrated.mind_map("m") == migrated.past_map("m", 4) == kept
	assert [entry.title for entry in migrated.maps()] == ["TODO"]
	migrated.db.close()


def test_a_batch_sent_again_after_a_lost_answer_is_made_once(client: TestClient, store: Store) -> None:
	auth = headers(store)
	map_id = client.post("/api/maps/import", content=EXPORT, headers=auth).json()["id"]
	batch = {"batch": "b1", "changes": [{"op": "add", "idea": {"id": "n1", "parent": "1", "title": "Once"}}]}
	answers = [client.post(f"/api/maps/{map_id}/changes", json=batch, headers=auth) for _ in range(2)]

	assert [answer.json() for answer in answers] == [{"revision": 1}, {"revision": 1}]
	assert [version.revision for version in store.history(map_id)] == [0, 1]


def test_every_field_of_an_idea_is_edited_kept_and_taken_back(client: TestClient, store: Store) -> None:
	auth = headers(store)
	map_id = client.post("/api/maps/import", content=EXPORT, headers=auth).json()["id"]
	fields = {
		"icons": "⭐", "boundary": "auto", "at": [300, -40], "task": "todo", "due": "2030-01-31",
		"links": [{"to": "4", "label": "then"}], "comments": [{"text": "Soon", "at": 5}],
		"files": [{"file": "f" * 32, "name": "plan.pdf", "type": "application/pdf", "size": 3}],
	}
	client.post(f"/api/maps/{map_id}/changes", json={"changes": [{"op": "edit", "id": "3"} | fields]}, headers=auth)
	read = {idea["id"]: idea for idea in client.get(f"/api/maps/{map_id}", headers=auth).json()["ideas"]}
	assert {name: read["3"][name] for name in fields} == fields

	emptied: JsonDict = {"op": "edit", "id": "3", "at": None, "links": []}
	client.post(f"/api/maps/{map_id}/changes", json={"changes": [emptied]}, headers=auth)
	read = {idea["id"]: idea for idea in client.get(f"/api/maps/{map_id}", headers=auth).json()["ideas"]}
	assert not {"at", "links"} & read["3"].keys()


def test_an_attached_file_goes_with_the_last_map_that_shows_it(client: TestClient, store: Store) -> None:
	auth = headers(store)
	name = client.post("/api/map-files", content=b"<script>", headers=auth).json()["file"]
	answer = client.get(f"/api/map-files/{name}", headers=auth)
	assert (answer.content, answer.headers["content-type"], answer.headers["content-disposition"]) == (
		b"<script>", "application/octet-stream", "attachment",
	)
	assert client.get(f"/api/map-files/{name}").status_code == 401
	assert client.get("/api/map-files/..%2Fhub.db", headers=auth).status_code == 404

	attached = Attachment(file=name, name="page.html", type="text/html", size=8)
	first, second = (store.create_map([Idea(id="r", title=title, files=(attached,))]).id for title in ("One", "Two"))
	store.forget_map(first)
	assert store.attachment(name)
	store.forget_map(second)
	assert not store.attachment(name)


def test_the_sessions_read_and_change_a_map_through_their_runners_connection(client: TestClient, store: Store) -> None:
	map_id = client.post("/api/maps/import", content=EXPORT, headers=headers(store)).json()["id"]

	png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mNk+A8AAQUBAScY42YAAAAASUVORK5CYII="
	name = store.keep_image("image/png", png)
	added = {"map": map_id, "changes": [
		{"op": "add", "idea": {"parent": "3", "title": "Infected"}, "index": 0},
		{"op": "edit", "id": "2", "image": store.keep_image("image/png", png)},
		{"op": "edit", "id": "5", "image": name},
		{"op": "add", "idea": {"parent": "5", "title": "Hidden", "image": store.keep_image("image/png", png)}},
	]}
	requests: list[dict[str, object]] = [
		{"method": "notifications/initialized"},
		{"id": 1, "method": "tools/list"},
		{"id": 2, "method": "tools/call", "params": {"name": "map_change", "arguments": added}},
		{"id": 3, "method": "tools/call", "params": {"name": "map_read", "arguments": {"map": map_id, "idea": "3", "depth": 1}}},
		{"id": 4, "method": "tools/call", "params": {"name": "map_read", "arguments": {"map": "nope"}}},
	]
	answers: list[Result | None] = []
	with runner(client, store.pair("server", "runner")) as socket:
		for number, request in enumerate(requests):
			send(socket, to_hub.Mcp(call=str(number), request=msgspec.Raw(json.dumps({"jsonrpc": "2.0"} | request).encode())))
			answer = decoded(receive_until(socket, "mcp_answer"))
			assert isinstance(answer, to_runner.McpAnswer) and answer.call == str(number)
			reply = json.loads(bytes(answer.answer))
			answers.append(reply and msgspec.convert(reply["result"], Result))

	initialized, tools, change, read, missing = answers
	assert initialized is None
	listed = ["map_list", "map_read", "map_change", "map_create", "map_work", "live_sessions"]
	assert tools and [tool["name"] for tool in tools.tools] == listed
	assert change and "Added: " in change.content[0]["text"]
	lines = read.content[0]["text"].splitlines() if read else []
	assert (lines[1], lines[3]) == ("- [3] Switch 2.0  (color: purple, collapsed)", f"  - [5] Maps  (image: {name})")
	assert read and read.content[1:] == [{"type": "text", "text": name}, {"type": "image", "mimeType": "image/png", "data": png}]
	assert lines[2].endswith("] Infected")
	assert missing and missing.is_error
	assert store.history(map_id)[-1].device == "server"


class Machine:
	""" A runner as the relay reads it, whose connection to the hub runs on a loop of its own thread. """
	machine: str = "server"

	def __init__(self) -> None:
		self.socket: Socket | None = None
		self.loop = asyncio.new_event_loop()
		threading.Thread(target=self.loop.run_forever, daemon=True).start()

	async def handle(self, message: to_runner.Message) -> None: ...

	async def connected(self) -> None: ...


class Hub:
	""" The hub at the other end of the connection, answering each request with the request it got. """

	def __init__(self, relay: Relay) -> None:
		self.relay = relay

	async def send(self, message: str) -> None:
		frame = to_hub.DECODER.decode(message)
		assert isinstance(frame, to_hub.Mcp)
		self.relay.answered(to_runner.McpAnswer(call=frame.call, answer=msgspec.Raw(b'{"echo": ' + bytes(frame.request) + b"}")))


def test_the_relay_hands_a_sessions_request_to_the_hub_and_its_answer_back() -> None:
	machine = Machine()
	relay = Relay(machine)

	def post(body: bytes, url: str = relay.servers["maps"]["url"]) -> tuple[int, bytes]:
		try:
			with urllib.request.urlopen(urllib.request.Request(url, data=body, method="POST")) as answer:
				return answer.status, answer.read()
		except urllib.error.HTTPError as error:
			error.close()
			return error.code, b""

	hook = f"{relay.url}/ask_first"
	away, unasked = post(b'{"id": 1}'), post(b"{}", hook)
	machine.socket = Hub(relay)
	assert (away, post(b'{"id": 1}')) == ((503, b""), (200, b'{"echo": {"id": 1}}'))
	# Claude Code lets the call through when its hook fails
	assert unasked[0] == 200 and json.loads(unasked[1])["hookSpecificOutput"]["permissionDecision"] == "deny"
	assert post(b"{}", hook) == (200, b'{"echo": {}}')
	assert post(b"{}", f"{relay.url}/other")[0] == 403
	machine.loop.call_soon_threadsafe(machine.loop.stop)


def test_a_runner_that_answered_a_session_serves_the_maps_at_the_same_address_at_its_next_start(tmp_path: Path) -> None:
	def started() -> Relay:
		return Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")])).relay

	relay = started()
	# Linux holds the port of a server that closed a connection first, which the end of the answer tells
	with socket.create_connection(("127.0.0.1", relay.server.server_port)) as client:
		client.sendall(b"GET / HTTP/1.0\r\n\r\n")
		assert client.makefile("rb").read()
	relay.server.shutdown()
	relay.server.server_close()

	assert started().servers == relay.servers

