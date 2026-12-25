""" The sister sessions of the PC and of the server as the hub shows them: their steps, their pictures and what a client asks. """
# Imports
import base64

import msgspec
import pytest
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner
from stouputils.typing import JsonDict

from clairechan.hub import copying
from clairechan.hub.store import Store
from clairechan.hub_protocol import steps
from clairechan.hub_protocol.events import asked_of


# Functions
def test_a_sister_session_s_prompt_shows_the_pictures_sent_with_it_even_told_again(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Tests", "state": "running", "session": "s1"}
	brief: JsonDict = {"kind": "prompt", "text": "Lance les tests."}
	typed: JsonDict = {"kind": "prompt", "text": "Regarde. (pictures: C:\\captures\\pasted-1.png)"}
	picture: JsonDict = {"type": "image/png", "data": base64.b64encode(b"\x89PNG fake").decode()}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({**child, "start": 0, "events": [brief]})
		receive_until(user, "conversation")
		user.send_json({"kind": "prompt", "conversation": "child-ab12", "text": "Regarde.", "images": [picture]})
		receive_until(on_pc, "child_prompt")

		on_pc.send_json({**child, "start": 1, "events": [dict(typed)]})
		shown = receive_until(user, "event", "prompt")
		[name] = shown["images"]
		assert (store.images / name).read_bytes() == b"\x89PNG fake"

		# The PC tells all its steps again each time it reconnects
		on_pc.send_json({**child, "state": "done", "start": 0, "events": [brief, dict(typed)]})
		assert [receive_until(user, "conversation")["rewritten"] for _ in range(2)] == [False, False]

		# A version of the PC that reads more of the transcript tells a step the hub lacks before the prompt
		told: list[JsonDict] = [brief, {"kind": "said", "text": "Je les lance."}, dict(typed)]
		on_pc.send_json({**child, "state": "done", "start": 0, "events": told})
		assert receive_until(user, "conversation")["rewritten"] is True
	assert [event.get("images") for event in store.events("child-ab12")] == [None, None, [name]]


def test_a_sister_session_s_tool_pictures_are_kept_and_its_context_is_asked_again_once_its_turn_ends(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Tests", "state": "running", "session": "s1"}
	tool: JsonDict = {"kind": "tool", "tool": "Read", "input": {"file_path": "shot.png"}, "use": "t1"}
	picture: JsonDict = {"type": "image/png", "data": base64.b64encode(b"\x89PNG fake").decode()}
	result: JsonDict = {"kind": "result", "use": "t1", "failed": False, "text": "", "images": [picture]}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({**child, "start": 0, "events": [tool, result]})
		[name] = receive_until(user, "event", "result")["images"]
		assert (store.images / name).read_bytes() == b"\x89PNG fake"

		on_pc.send_json({**child, "state": "done", "start": 2, "events": []})
		assert receive_until(on_pc, "context")["conversation"] == "child-ab12"

	# A PC that connects again is told the steps kept, and one that tells them all the same rewrites nothing
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		assert receive_until(on_pc, "copies")["steps"] == {"child-ab12": steps.digests([tool, result])}
		on_pc.send_json({**child, "start": 0, "events": [tool, result]})
		assert receive_until(user, "conversation")["rewritten"] is False
	assert [event["kind"] for event in store.events("child-ab12")] == ["tool", "result"]


def test_a_child_session_of_the_pc_shows_among_the_conversations_with_what_it_did_and_takes_a_message(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Rêve", "state": "running", "session": "s1"}
	brief = {"kind": "prompt", "text": "Range la mémoire."}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({**child, "events": [brief]})
		shown = receive_until(user, "conversation")
		assert (shown["id"], shown["title"], shown["child"], shown["runner"]) == ("child-ab12", "Rêve", "running", "pc")

		on_pc.send_json({**child, "state": "done", "events": [brief, {"kind": "reply", "text": "Trois notes fusionnées."}]})
		assert receive_until(user, "conversation")["child"] == "done"
		events = client.get("/api/conversations/child-ab12/events", headers={"Authorization": f"Bearer {phone}"}).json()
		assert [event["text"] for event in events] == ["Range la mémoire.", "Trois notes fusionnées."]

		picture: JsonDict = {"type": "image/png", "data": "iVBO"}
		user.send_json({"kind": "prompt", "conversation": "child-ab12", "text": "Et ensuite ?", "images": [picture]})
		typed = receive_until(on_pc, "child_prompt")
		assert (typed["conversation"], typed["text"], typed["images"]) == ("child-ab12", "Et ensuite ?", [picture])
		# What it runs with, told alone as a client opens it, keeps its state and its steps
		on_pc.send_json({"kind": "child", "conversation": "child-ab12", "model": "opus", "effort": "max"})
		shown = receive_until(user, "conversation")
		assert [shown[key] for key in ("child", "model", "effort")] == ["done", "opus", "max"]
		# Told again without anything new, it does not move up the list
		on_pc.send_json({**child, "state": "done", "events": []})
		on_pc.send_json({"kind": "adopt", "conversation": "voice-1", "title": "Le projet"})
		assert receive_until(user, "conversation")["id"] == "voice-1"
	assert [event["kind"] for event in store.events("child-ab12")] == ["prompt", "reply"]


def test_a_sister_session_of_the_server_takes_what_a_conversation_takes_and_changes_account_once_its_machine_says_so(
	store: Store, client: TestClient,
) -> None:
	phone, server = store.pair("phone", "client"), store.pair("server", "runner")
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Inventaire", "session": "s1", "model": "opus"}
	asked: list[JsonDict] = [
		{"kind": "prompt", "text": "Et ensuite ?"}, {"kind": "model", "model": "sonnet", "effort": "", "account": "max"},
		{"kind": "stop"}, {"kind": "background"}, {"kind": "context"}, {"kind": "promote"},
	]
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server) as on_server:
		on_server.send_json({"kind": "accounts", "names": ["pro", "max"], "models": {}, "labels": {}, "versions": {}})
		on_server.send_json({**child, "state": "done", "events": [{"kind": "prompt", "text": "Range.", "at": 5.0}]})
		assert receive_until(user, "conversation")["updated"] == 5.0
		for each in asked:
			user.send_json({**each, "conversation": "child-ab12"})
		told = [receive_until(on_server, kind) for kind in ("child_prompt", "model", "stop", "background", "context", "promote")]
		assert (told[0]["text"], told[1]["model"], told[1]["account"]) == ("Et ensuite ?", "sonnet", "max")

		# Its account is the one its machine says it runs on, once it went there
		assert [each.account for each in store.conversations()] == [""]
		moved: JsonDict = {"kind": "session", "session": "s1", "account": "max"}
		on_server.send_json({"kind": "event", "conversation": "child-ab12", "event": moved})
		while receive_until(user, "conversation")["account"] != "max":
			pass
	conversation = store.conversation("child-ab12")
	assert conversation and (conversation.child, conversation.model) == ("done", "sonnet")
	assert [(event["kind"], event["at"]) for event in store.events("child-ab12")] == [("prompt", 5.0)]


def test_a_conversation_becomes_a_sister_session_that_keeps_its_history_and_follows_its_transcript_from_there(
	store: Store, client: TestClient,
) -> None:
	phone, server = store.pair("phone", "client"), store.pair("server", "runner")
	made: JsonDict = {"kind": "child", "conversation": "c1", "title": "Inventaire", "session": "s1"}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server) as on_server:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range.", "runner": "server", "images": []})
		conversation = receive_until(on_server, "prompt")["conversation"]
		made["conversation"] = conversation
		for event in ({"kind": "session", "session": "s1", "account": "max"}, {"kind": "reply", "text": "Rangé."}):
			on_server.send_json({"kind": "event", "conversation": conversation, "event": event})
		receive_until(user, "event", "reply")

		user.send_json({"kind": "promote", "conversation": conversation})
		assert receive_until(on_server, "promote")["conversation"] == conversation
		on_server.send_json({**made, "state": "made"})
		receive_until(user, "event", "sister")
		while receive_until(user, "conversation")["child"] != "done":
			pass

		# Its transcript tells what it gained since: what the hub kept before stays, and is not compared with it
		step = {"kind": "prompt", "text": "Et ensuite ?", "at": 9.0}
		on_server.send_json({**made, "state": "running", "start": 0, "events": [step]})
		assert receive_until(user, "event", "prompt")["text"] == "Et ensuite ?"
		on_server.send_json({**made, "state": "running", "start": 0, "events": [step]})
		on_server.send_json({**made, "state": "done", "start": 1, "events": [{"kind": "reply", "text": "Fini.", "at": 10.0}]})
		assert receive_until(user, "event", "reply")["text"] == "Fini."
	assert [event["kind"] for event in store.events(conversation)] == ["prompt", "reply", "sister", "prompt", "reply"]


def test_the_requests_of_a_sister_session_are_asked_the_clients_until_its_machine_says_it_waits_no_more(
	store: Store, client: TestClient,
) -> None:
	phone, server = store.pair("phone", "client"), store.pair("server", "runner")
	headers = {"Authorization": f"Bearer {phone}"}
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Inventaire", "state": "running", "session": "s1"}
	brief, said = {"kind": "prompt", "text": "Range."}, {"kind": "said", "text": "Je range."}
	first, second = (
		msgspec.to_builtins(asked_of(request, "Bash", {"command": f"touch {request}.txt"})) for request in ("r1", "r2")
	)
	verdict: JsonDict = {"kind": "verdict", "conversation": "child-ab12", "request": "r1", "allowed": True}

	def waiting() -> str | None:
		[session] = client.get("/api/live", headers=headers).json()["sessions"]
		return session["asked"]["request"] if session.get("asked") else None

	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		with runner(client, server) as on_server:
			on_server.send_json({**child, "start": 0, "events": [brief], "asked": [first]})
			assert receive_until(user, "event", "asked")["detail"]["fields"][0]["preview"] == "touch r1.txt"
			assert waiting() == "r1"
			user.send_json(verdict)
			told = receive_until(on_server, "verdict")
			assert [told[key] for key in ("conversation", "request", "allowed")] == ["child-ab12", "r1", True]

			# A machine whose code does not know the requests closes none, and one asked again is not asked twice
			on_server.send_json({**child, "start": 1, "events": [said]})
			on_server.send_json({**child, "start": 0, "events": [brief, said], "asked": [first, second]})
			assert receive_until(user, "event", "asked")["request"] == "r2"
			on_server.send_json({**child, "start": 2, "events": [], "asked": [second]})
			assert receive_until(user, "event", "answered")["request"] == "r1"
			assert waiting() == "r2"
			on_server.send_json({**child, "state": "done", "start": 2, "events": [{"kind": "reply", "text": "Rangé."}]})
			assert receive_until(user, "event", "answered")["request"] == "r2"
			assert waiting() is None

		# Answered while its machine is away, the request is not lost without a word
		user.send_json(verdict)
		assert receive_until(user, "error")["text"] == "No runner is connected."
	assert [event["kind"] for event in store.events("child-ab12")] == [
		"prompt", "asked", "said", "asked", "answered", "reply", "answered",
	]


def test_a_sister_session_at_rest_becomes_a_conversation_the_pc_resumes(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Tests", "session": "s1", "cwd": "D:/dev", "events": []}
	asked: JsonDict = {"kind": "promote", "conversation": "child-ab12"}
	context: JsonDict = {
		"kind": "context", "model": "opus", "used": 90_000, "window": 1_000_000, "categories": [], "mcp_tools": [], "mcp_deferred": [],
		"agents": [],
	}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({**child, "state": "running"})
		receive_until(user, "conversation")
		user.send_json(asked)
		assert receive_until(user, "error")["text"] == "It runs a turn: move it once done."

		on_pc.send_json({**child, "state": "done", "model": "opus", "effort": "max"})
		on_pc.send_json({"kind": "event", "conversation": "child-ab12", "event": context})
		receive_until(user, "context")
		user.send_json(asked)
		assert receive_until(on_pc, "promote")["conversation"] == "child-ab12"
		on_pc.send_json({"kind": "adopt", "conversation": "child-ab12", "title": "Tests"})
		shown = receive_until(user, "conversation")
		assert [shown[key] for key in ("child", "title", "model", "effort", "autocompact")] == ["", "Tests", "opus", "max", 1_000_000]
		held: JsonDict = {"kind": "session", "session": "s1", "account": "pro"}
		on_pc.send_json({"kind": "event", "conversation": "child-ab12", "event": held})
		assert receive_until(user, "conversation")["account"] == "pro"

		# What its watch still tells leaves it a conversation
		on_pc.send_json({**child, "state": "done"})
		user.send_json({"kind": "prompt", "conversation": "child-ab12", "text": "Et ensuite ?", "images": []})
		sent = receive_until(on_pc, "prompt")
		assert [sent[key] for key in ("session", "account", "cwd", "autocompact")] == ["s1", "pro", "D:/dev", 1_000_000]


def test_a_sister_session_sent_to_another_machine_is_made_a_conversation_first_then_goes_there(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	# The machine of the test has no copy of the session to bring up to date
	monkeypatch.setattr(copying, "FRESH_WAIT_S", 0.05)
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Tests", "session": "s1", "cwd": "D:/dev", "events": []}
	asked: JsonDict = {"kind": "move", "conversation": "child-ab12", "runner": "server"}
	watching = client.websocket_connect(f"/ws/client?token={phone}")
	with watching as user, runner(client, pc) as on_pc, runner(client, server) as on_server:
		on_pc.send_json({**child, "state": "running"})
		receive_until(user, "conversation")
		user.send_json(asked)
		assert receive_until(user, "error")["text"] == "It runs a turn: move it once done."
		# Refused, the move is not kept for the day it becomes a conversation
		on_pc.send_json({**child, "state": "done"})
		user.send_json({"kind": "promote", "conversation": "child-ab12"})
		receive_until(on_pc, "promote")
		on_pc.send_json({**child, "state": "done"})
		while receive_until(user, "conversation")["child"] != "done":
			pass

		user.send_json(asked)
		assert receive_until(on_pc, "promote")["conversation"] == "child-ab12"
		on_pc.send_json({"kind": "adopt", "conversation": "child-ab12", "title": "Tests"})
		assert receive_until(on_pc, "forget")["conversation"] == "child-ab12"
		while (shown := receive_until(user, "conversation"))["runner"] != "server":
			pass
		assert shown["child"] == ""
		user.send_json({"kind": "prompt", "conversation": "child-ab12", "text": "Et ensuite ?", "images": []})
		assert receive_until(on_server, "prompt")["text"].endswith("Et ensuite ?")


def test_a_child_session_s_steps_reach_the_clients_as_they_come_and_are_kept_once(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Tests", "state": "running", "session": "s1"}
	brief, said = {"kind": "prompt", "text": "Lance les tests."}, {"kind": "said", "text": "Je lance."}
	tool = {"kind": "tool", "tool": "Bash", "input": {"command": "pytest"}}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({**child, "start": 0, "events": [brief, said]})
		assert receive_until(user, "event", "said")["text"] == "Je lance."
		on_pc.send_json({**child, "start": 2, "events": [tool]})
		shown = receive_until(user, "event")
		assert shown["conversation"] == "child-ab12"
		assert shown["event"]["tool"] == "Bash" and shown["event"]["input"] == {"command": "pytest"}
		assert receive_until(user, "conversation")["rewritten"] is False

		# Told everything again, as after a reconnection, the hub keeps nothing twice
		on_pc.send_json({**child, "start": 0, "events": [brief, said, tool]})
		# A step that differs from the hub's replaces it and what followed, and the clients read the history again
		on_pc.send_json({**child, "state": "done", "start": 1, "events": [{"kind": "reply", "text": "Rien à lancer."}]})
		assert receive_until(user, "conversation")["rewritten"] is True
		# Steps that follow some the hub never had wait until the runner tells them all
		on_pc.send_json({**child, "state": "done", "start": 9, "events": [said]})
		on_pc.send_json({"kind": "adopt", "conversation": "voice-1", "title": "Le projet"})
		assert receive_until(user, "conversation")["id"] == "voice-1"
	assert [(event["kind"], event.get("text")) for event in store.events("child-ab12")] == [
		("prompt", "Lance les tests."), ("reply", "Rien à lancer."),
	]

