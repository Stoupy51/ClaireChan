""" The hub's live view: how far the turn of each session is, the idea of a mind map it said it works on,
what happened lately, and what a session reads of the others. """
# Imports
import json

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner, send
from starlette.testclient import WebSocketTestSession
from stouputils.typing import JsonDict

from clairechan.hub.store import Conversation, Store
from clairechan.hub.store.maps import Idea
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.events import asked_of

# Constants
IDEAS: list[Idea] = [
	Idea(id="root", title="TODO"),
	Idea(id="site", parent="root", title="Le site"),
	Idea(id="menu", parent="site", title="Refaire le menu", task="done"),
	Idea(id="phone", parent="site", title="Tester sur téléphone", task="todo"),
]


# Functions
def on_server(store: Store, title: str) -> Conversation:
	conversation = store.create(title)
	conversation.runner = "server"
	store.save(conversation)
	return conversation


def tell(socket: WebSocketTestSession, conversation: str, *events: to_hub.Events) -> None:
	""" What the runner of a conversation tells the hub of its turn. """
	for event in events:
		send(socket, to_hub.Event(conversation=conversation, event=event))


def view(client: TestClient, store: Store) -> JsonDict:
	return client.get("/api/live", headers={"Authorization": f"Bearer {store.pair('tablet', 'client')}"}).json()


def called(socket: WebSocketTestSession, tool: str, arguments: dict[str, str]) -> str:
	""" What a tool of the hub answers a session of the runner. """
	request = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": tool, "arguments": arguments}}
	send(socket, to_hub.Mcp(call="c", request=msgspec.Raw(json.dumps(request).encode())))
	answer = decoded(receive_until(socket, "mcp_answer"))
	assert isinstance(answer, to_runner.McpAnswer)
	return json.loads(bytes(answer.answer))["result"]["content"][0]["text"]


@pytest.mark.parametrize("tool", ["mcp__maps__map_work", "maps.map_work"])
def test_a_session_that_says_its_idea_is_shown_on_it_until_the_user_corrects_it(client: TestClient, store: Store, tool: str) -> None:
	map_id, site = store.create_map(IDEAS).id, on_server(store, "Le site").id
	phone = store.pair("phone", "client")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("server", "runner")) as server:
		tell(server, site, to_hub.Prompt(text="Refais le menu."), to_hub.Tool(tool=tool, input={"map": map_id, "idea": "menu"}))
		assert receive_until(user, "work") == {"kind": "work", "conversation": site, "map": map_id, "idea": "menu"}

		# An idea no map has changes nothing: the next one told is the user's
		tell(server, site, to_hub.Tool(tool=tool, input={"map": map_id, "idea": "nope"}))
		user.send_json({"kind": "work", "conversation": site, "map": map_id, "idea": "site"})
		assert receive_until(user, "work")["idea"] == "site"
		[shown] = view(client, store)["sessions"]
		assert shown["work"] == {"map": map_id, "idea": "site", "path": ["TODO", "Le site"], "tasks": [
			{"subject": "Refaire le menu", "status": "completed"}, {"subject": "Tester sur téléphone", "status": "pending"},
		]}

		user.send_json({"kind": "work", "conversation": site})
		assert receive_until(user, "work")["map"] == ""
	assert store.works() == {}


def test_the_view_tells_how_far_each_turn_is_and_leaves_out_the_ones_long_ended(client: TestClient, store: Store) -> None:
	site, old = on_server(store, "Le site").id, on_server(store, "Hier").id
	store.add_events(old, [("prompt", {"text": "Range."}), ("reply", {"text": "Rangé."})])
	with store.db:
		store.db.execute("UPDATE events SET at = at - 13 * 3600")

	phone = store.pair("phone", "client")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("server", "runner")) as server:
		steps = [to_hub.Tool(tool="Bash", input={"command": f"step {number}"}) for number in range(8)]
		asked = asked_of("r1", "Bash", {"command": "rm -r build", "description": "Vider le dossier"})
		tell(server, site, to_hub.Prompt(text="Refais le menu."), *steps, to_hub.Said(text="Presque."), asked)
		receive_until(user, "event", "asked")
		[shown] = view(client, store)["sessions"]
		assert (shown["conversation"], shown["tools"], shown["said"], shown["asked"]["request"]) == (site, 8, "Presque.", "r1")
		assert [step["input"]["command"] for step in shown["steps"]] == [f"step {number}" for number in range(2, 8)]
		assert "ended" not in shown

		tell(server, site, to_hub.Answered(request="r1"), to_hub.Reply(text="Refait."))
		receive_until(user, "event", "reply")
		seen = view(client, store)
	[shown] = seen["sessions"]
	assert (shown["ended"]["kind"], shown["said"], "asked" in shown) == ("reply", "Refait.", False)
	told = [(moment["kind"], moment["text"]) for moment in seen["moments"] if moment["conversation"] == site]
	assert told == [("started", "Refais le menu."), ("asked", "Run a command: Vider le dossier"), ("ended", "Refait.")]


def test_a_session_the_user_dismissed_leaves_the_view_until_its_next_turn(client: TestClient, store: Store) -> None:
	site = on_server(store, "Le site").id
	phone = store.pair("phone", "client")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("server", "runner")) as server:
		tell(server, site, to_hub.Prompt(text="Refais le menu."), to_hub.Reply(text="Refait."))
		receive_until(user, "event", "reply")
		user.send_json({"kind": "dismiss", "conversation": site})
		assert receive_until(user, "dismissed") == {"kind": "dismissed", "conversation": site}
		assert view(client, store)["sessions"] == []

		tell(server, site, to_hub.Prompt(text="Et le pied de page."), to_hub.Reply(text="Refait aussi."))
		receive_until(user, "event", "reply")
		[shown] = view(client, store)["sessions"]
	assert shown["said"] == "Refait aussi."


def test_a_dream_gives_all_its_steps_and_a_sister_session_says_its_idea(client: TestClient, store: Store) -> None:
	map_id = store.create_map(IDEAS).id
	steps: list[JsonDict] = [
		{"kind": "prompt", "text": "Range la mémoire."},
		{"kind": "tool", "tool": "ToolSearch", "input": {"query": "select:mcp__clairechan__dream_digest"}},
		{"kind": "tool", "tool": "mcp__clairechan__dream_digest", "input": {}},
		{"kind": "said", "text": "Deux extraits."},
		*({"kind": "tool", "tool": "Agent", "input": {"description": f"Extrait {number}", "model": "sonnet"}} for number in (1, 2)),
		{"kind": "tool", "tool": "mcp__maps__map_work", "input": {"map": map_id, "idea": "site"}},
	]
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Rêve", "state": "running", "session": "s1"}
	phone = store.pair("phone", "client")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("pc", "runner")) as pc:
		pc.send_json({**child, "start": 0, "events": steps})
		assert receive_until(user, "work")["conversation"] == "child-ab12"
		[shown] = view(client, store)["sessions"]
	assert (shown["dream"], shown["tools"], shown["work"]["path"]) == (True, 5, ["TODO", "Le site"])
	assert [step.get("tool") or step["text"] for step in shown["steps"]] == [
		"ToolSearch", "mcp__clairechan__dream_digest", "Deux extraits.", "Agent", "Agent", "mcp__maps__map_work",
	]


def test_the_timeline_tells_what_a_session_wrote_to_another_once_it_wrote_it(client: TestClient, store: Store) -> None:
	sender, receiver = on_server(store, "Le site").id, store.create("Tests").id
	with runner(client, store.pair("server", "runner")) as server:
		tell(server, sender, to_hub.Prompt(text="Refais le menu."))
		# Answered once the hub wrote the prompt: `view` writes to the same database from this thread
		called(server, "map_list", {})
		# The view reads the messages through the whole history, which it does again only for a step that holds one
		assert [moment["kind"] for moment in view(client, store)["moments"]] == ["started"]
		tell(server, sender, to_hub.Tool(tool="SendMessage", input={"to": "Tests", "message": "Les tests passent ?"}, use="t1"))
		called(server, "map_list", {})
		moment = view(client, store)["moments"][-1]
	assert moment | {"id": 0, "at": 0} == {
		"id": 0, "at": 0, "kind": "message", "conversation": sender, "text": "Les tests passent ?", "name": "Le site",
		"to": receiver, "to_name": "Tests",
	}


def test_a_session_is_told_the_idea_it_named_and_reads_what_the_others_do(client: TestClient, store: Store) -> None:
	map_id, site = store.create_map(IDEAS).id, on_server(store, "Le site").id
	work = {"map": map_id, "idea": "menu"}
	with runner(client, store.pair("server", "runner")) as server:
		tell(server, site, to_hub.Prompt(text="Refais le menu."), to_hub.Tool(tool="mcp__maps__map_work", input=dict(work)))
		assert called(server, "map_work", work) == "The user sees you on TODO > Le site > Refaire le menu."
		assert "has no idea nope" in called(server, "map_work", work | {"idea": "nope"})
		read = called(server, "live_sessions", {})
	assert read.splitlines() == [
		f"Le site [{site}]: works for 0 min, on server",
		"  works on: TODO > Le site > Refaire le menu",
		"  steps: 1 of 1 done",
		f"  last call: mcp__maps__map_work {json.dumps(work, separators=(',', ':'))}",
	]


def test_a_session_whose_machine_went_away_in_the_middle_of_its_turn_works_no_more(client: TestClient, store: Store) -> None:
	site, token = on_server(store, "Le site").id, store.pair("server", "runner")
	with runner(client, token) as server:
		tell(server, site, to_hub.Prompt(text="Refais le menu."), to_hub.Said(text="Je regarde."))
		assert "works for 0 min" in called(server, "live_sessions", {})
	with runner(client, token) as server:
		assert called(server, "live_sessions", {}).splitlines() == [
			f"Le site [{site}]: stopped 0 min ago, on server", "  last said: Je regarde.",
		]

