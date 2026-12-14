""" The hub's mind maps: a MindMeister export imported whole, the changes of a page told to the others, and the MCP tools. """
# Imports
import json

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import receive_until

from clairechan.hub.maps import mindmeister
from clairechan.hub.store import Store
from clairechan.hub.store.maps import Add, Edit, Idea, Move, Remove, Tree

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
		"id": map_id, "title": "TODO", "revision": 0, "updated": 0, "ideas": 5,
	}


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


def test_the_sessions_read_and_change_a_map_through_the_mcp_tools_with_a_maps_token_only(client: TestClient, store: Store) -> None:
	map_id = client.post("/api/maps/import", content=EXPORT, headers=headers(store)).json()["id"]
	maps = headers(store, "maps")

	def rpc(method: str, params: dict[str, object]) -> Result:
		answer = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params}, headers=maps)
		return msgspec.convert(answer.json()["result"], Result)

	assert client.post("/mcp", json={"id": 1, "method": "tools/list"}, headers=headers(store, "runner")).status_code == 401
	assert [tool["name"] for tool in rpc("tools/list", {}).tools] == ["map_list", "map_read", "map_change", "map_create"]
	added = {"map": map_id, "changes": [{"op": "add", "idea": {"parent": "3", "title": "Infected"}, "index": 0}]}
	assert "Added: " in rpc("tools/call", {"name": "map_change", "arguments": added}).content[0]["text"]
	lines = rpc("tools/call", {"name": "map_read", "arguments": {"map": map_id, "idea": "3"}}).content[0]["text"].splitlines()

	assert lines[1] == "- [3] Switch 2.0  (color: purple, collapsed)"
	assert lines[2].endswith("] Infected")
	assert lines[3] == "  - [5] Maps"
	assert rpc("tools/call", {"name": "map_read", "arguments": {"map": "nope"}}).is_error

