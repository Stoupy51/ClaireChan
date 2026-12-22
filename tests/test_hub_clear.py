""" The clear of a conversation's context, and its undo while no prompt has followed it. """
# Imports
from fastapi.testclient import TestClient
from hub_clients import held_on_the_pc, receive_until, runner

from clairechan.hub.store import Store
from clairechan.hub_protocol import to_runner


# Functions
def test_a_clear_gives_the_next_prompt_an_empty_history_and_a_session_started_afresh(store: Store, client: TestClient) -> None:
	phone, pc, conversation = held_on_the_pc(store, client, 0.05)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "/clear"})
		cleared = receive_until(on_pc, "prompt")
		assert receive_until(user, "event", "cleared")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et le pied ?"})
		prompt = receive_until(on_pc, "prompt")
	assert cleared["text"] == to_runner.CLEAR
	assert cleared["session"] not in ("", "s1")
	assert (prompt["text"], prompt["history"], prompt["session"]) == ("Et le pied ?", "", cleared["session"])


def test_a_clear_no_prompt_followed_is_undone_and_its_session_resumed(store: Store, client: TestClient) -> None:
	phone, pc, conversation = held_on_the_pc(store, client, 0.05)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "/clear"})
		assert receive_until(on_pc, "prompt")["session"] != "s1"
		# A Claude Code started afresh meanwhile tells a session of its own
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "session", "session": "s2", "account": ""}})
		while receive_until(user, "conversation")["session"] != "s2":
			pass
		user.send_json({"kind": "unclear", "conversation": conversation})
		assert receive_until(user, "conversation")["rewritten"]
		undone = receive_until(on_pc, "prompt")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et le pied ?"})
		prompt = receive_until(on_pc, "prompt")
	assert (undone["text"], undone["session"]) == (to_runner.CLEAR, "s1")
	assert prompt["session"] == "s1"
	assert "Refais le menu." in prompt["history"]
	assert "cleared" not in [event["kind"] for event in store.events(conversation)]


def test_a_clear_a_prompt_followed_is_no_longer_undone(store: Store, client: TestClient) -> None:
	phone, pc, conversation = held_on_the_pc(store, client, 0.05)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "/clear"})
		cleared = receive_until(on_pc, "prompt")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et le pied ?"})
		receive_until(on_pc, "prompt")
		user.send_json({"kind": "unclear", "conversation": conversation})
		user.send_json({"kind": "rename", "conversation": conversation, "title": "Pied"})
		assert receive_until(on_pc, "rename")
	assert store.conversations()[0].session == cleared["session"]
	assert "cleared" in [event["kind"] for event in store.events(conversation)]


def test_a_clear_is_refused_while_its_conversation_runs_a_turn(store: Store, client: TestClient) -> None:
	phone, pc, conversation = held_on_the_pc(store, client, 0.05)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et le pied ?"})
		assert receive_until(on_pc, "prompt")["text"] == "Et le pied ?"
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "/clear"})
		assert receive_until(user, "error")["text"] == "It runs a turn: clear it once done."
	assert store.conversations()[0].session == "s1"


def test_a_clear_is_refused_while_the_machine_of_its_conversation_is_away(store: Store, client: TestClient) -> None:
	phone, _pc, conversation = held_on_the_pc(store, client, 0.05)
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "/clear"})
		assert receive_until(user, "error")["text"] == "Its machine is out of reach: clear it once back."
	assert store.conversations()[0].session == "s1"

