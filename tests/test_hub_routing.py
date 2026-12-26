""" Where a prompt goes, which queue it waits in, and what the hub keeps of the turns that run. """
# Imports
import asyncio
import base64
import json
from pathlib import Path
from typing import cast  # noqa: TID251 # the fake sockets stand in for starlette's WebSocket, which they do not subclass

import pytest
from claude_hooks import payload
from fastapi import WebSocket, WebSocketDisconnect
from fastapi.testclient import TestClient
from hub_clients import ears, held_on_the_pc, receive_until, runner
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.hub import clients, copying, runners
from clairechan.hub.server import Hub, create_app
from clairechan.hub.store import Conversation, Store
from clairechan.hub_protocol import to_runner


# Functions
def test_a_prompt_goes_to_the_pc_while_it_is_on_and_waits_for_it_while_it_is_away_instead_of_going_to_the_server(
	store: Store, client: TestClient,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server):
		user.receive_json()
		with runner(client, pc) as on_pc:
			assert receive_until(user, "runners")["runners"] == ["server"]
			assert receive_until(user, "runners")["runners"] == ["pc", "server"]
			user.send_json({"kind": "prompt", "conversation": "", "text": "Range le dossier Téléchargements."})
			prompt = receive_until(on_pc, "prompt")
			assert prompt["text"] == "Range le dossier Téléchargements."
			assert prompt["session"] == ""
			conversation = prompt["conversation"]
			session = {"kind": "session", "session": "s1", "account": "perso"}
			on_pc.send_json({"kind": "event", "conversation": conversation, "event": session})
			on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "reply", "text": "C'est rangé."}})
			assert receive_until(user, "event", "reply")["text"] == "C'est rangé."
		while receive_until(user, "runners")["runners"] != ["server"]:
			pass

		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et le Bureau ?"})
		waiting = receive_until(user, "queue")
		assert ([item["text"] for item in waiting["items"]], waiting["late"]) == (["Et le Bureau ?"], False)
		assert (store.conversations()[0].runner, store.conversations()[0].session) == ("pc", "s1")

		with runner(client, pc) as on_pc:
			resumed = receive_until(on_pc, "prompt")
			assert (resumed["text"], resumed["session"]) == ("Et le Bureau ?", "s1")
			assert receive_until(user, "queue")["items"] == []
	assert store.conversations()[0].title == "Range le dossier Téléchargements"


def test_a_prompt_whose_machine_stays_away_past_the_grace_keeps_waiting_and_the_phone_is_told_it_is_late(
	store: Store, client: TestClient,
) -> None:
	phone, pc, conversation = held_on_the_pc(store, client, 0.05)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("server", "runner")):
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et le pied ?"})
		assert receive_until(user, "queue")["late"] is False
		late = receive_until(user, "queue")
		assert ([item["text"] for item in late["items"]], late["late"]) == (["Et le pied ?"], True)
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et les couleurs ?"})
		assert [item["text"] for item in receive_until(user, "queue")["items"]] == ["Et le pied ?", "Et les couleurs ?"]
		with client.websocket_connect(f"/ws/client?token={phone}") as other:
			assert other.receive_json()["late"] == [conversation]

		with runner(client, pc) as on_pc:
			assert receive_until(on_pc, "prompt")["text"] == "Et le pied ?"
			assert receive_until(on_pc, "prompt")["text"] == "Et les couleurs ?"
			assert receive_until(user, "queue") == {"kind": "queue", "conversation": conversation, "items": [], "late": False}


def test_a_late_machines_waiting_prompts_may_be_cancelled_or_moved_by_hand_to_a_machine_that_resumes_from_the_history(
	store: Store, client: TestClient,
) -> None:
	phone, _pc, conversation = held_on_the_pc(store, client, 0.05)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("server", "runner")) as on_server:
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Oublie ça."})
		while not (waiting := receive_until(user, "queue"))["late"]:
			pass
		user.send_json({"kind": "unqueue", "conversation": conversation, "id": waiting["items"][0]["id"]})
		assert receive_until(user, "queue") == {"kind": "queue", "conversation": conversation, "items": [], "late": False}

		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et le pied ?"})
		while not receive_until(user, "queue")["late"]:
			pass
		user.send_json({"kind": "move", "conversation": conversation, "runner": "server"})
		prompt = receive_until(on_server, "prompt")
		assert (prompt["text"], prompt["session"]) == ("Et le pied ?", "")
		assert "User: Refais le menu.\nClaire: Refait." in prompt["history"]
		assert store.conversations()[0].runner == "server"


def test_the_pc_takes_back_what_the_server_ran_while_it_was_away_but_not_what_the_user_put_there(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(copying, "FRESH_WAIT_S", 0.5)
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("server", "runner")) as on_server:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le dossier Téléchargements."})
		conversation = receive_until(on_server, "prompt")["conversation"]
		on_server.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "reply", "text": "Rangé aussi."}})
		receive_until(user, "event", "reply")

		with runner(client, pc) as back:
			while "pc" not in receive_until(user, "runners")["runners"]:
				pass
			user.send_json({"kind": "prompt", "conversation": conversation, "text": "Merci."})
			assert receive_until(on_server, "forget")["conversation"] == conversation
			taken_back = receive_until(back, "prompt")
			assert (taken_back["moved"], taken_back["session"]) == (True, "")
			assert "Claire: Rangé aussi." in taken_back["history"]

			user.send_json({"kind": "prompt", "conversation": "", "text": "Reste là-bas.", "runner": "server"})
			chosen = receive_until(on_server, "prompt")["conversation"]
			on_server.send_json({"kind": "event", "conversation": chosen, "event": {"kind": "reply", "text": "J'y reste."}})
			receive_until(user, "event", "reply")
			user.send_json({"kind": "prompt", "conversation": chosen, "text": "Encore."})
			assert receive_until(on_server, "prompt")["text"] == "Encore."


def test_what_each_turn_used_is_kept_and_summed_up_for_paired_clients_with_a_warning_once_the_context_is_heavy(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	conversation = store.create("Le site")
	conversation.runner = "pc"
	store.save(conversation)
	used = {"input": 3, "output": 40, "cache_read": 9000, "cache_write": 500, "cost": 0.02, "duration_ms": 60000, "steps": 2}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		for context in (9503, 360_000):
			fields = used | {"context": context, "model": "claude-opus-5-5", "account": "pro"}
			on_pc.send_json({"kind": "event", "conversation": conversation.id, "event": {"kind": "usage", **fields}})
			told = receive_until(user, "usage")
		assert (told["context"], told["heavy"]) == (360_000, True)

	assert client.get("/api/usage").status_code == 401
	summary = client.get("/api/usage?days=7", headers={"Authorization": f"Bearer {phone}"}).json()
	assert summary["total"]["turns"] == 2
	assert summary["total"]["cache_read"] == 18000
	assert summary["total"]["peak_context"] == 360_000
	assert [row["turns"] for row in summary["days"]] == [2]
	assert summary["conversations"] == [{
		"id": conversation.id, "title": "Le site", "turns": 2, "input": 6, "output": 80, "cache_read": 18000, "cache_write": 1000,
		"cost": 0.04, "duration_ms": 120000, "steps": 4, "peak_context": 360_000, "context": 360_000,
	}]
	assert (summary["models"][0]["model"], summary["models"][0]["runner"]) == ("claude-opus-5-5", "pc")
	assert store.events(conversation.id) == []


def test_what_fills_a_conversations_context_is_passed_on_and_asked_again_of_its_runner_when_the_phone_opens_it(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	conversation = store.create("Le site")
	conversation.runner = "pc"
	store.save(conversation)
	measured: JsonDict = {
		"model": "claude-opus-5-5", "used": 1200, "window": 1_000_000, "categories": [],
		"mcp_tools": ["mcp__a__b"], "mcp_deferred": [], "agents": ["worker"],
	}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({"kind": "event", "conversation": conversation.id, "event": {"kind": "context", **measured}})
		assert receive_until(user, "context") == {"kind": "context", "conversation": conversation.id, **measured, "added": 0}
		on_pc.send_json({"kind": "event", "conversation": conversation.id, "event": {"kind": "context", **measured, "used": 1500}})
		assert receive_until(user, "context")["added"] == 300

		user.send_json({"kind": "context", "conversation": conversation.id})
		told = receive_until(user, "context")
		assert (told["used"], told["added"]) == (1500, 300)
		assert receive_until(on_pc, "context") == {"kind": "context", "conversation": conversation.id}
		on_pc.send_json({"kind": "event", "conversation": conversation.id, "event": {"kind": "context", **measured, "used": 1500}})
		assert receive_until(user, "context")["added"] == 300

		# The end of a turn tells the size without a measure, which a client that opens the conversation later is given
		on_pc.send_json({"kind": "event", "conversation": conversation.id, "event": {"kind": "usage", "context": 1900}})
		user.send_json({"kind": "context", "conversation": conversation.id})
		assert receive_until(user, "context")["used"] == 1900
	assert store.events(conversation.id) == []


def test_a_conversation_moved_to_another_machine_is_forgotten_where_it_was_and_resumes_there_from_its_history(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(copying, "FRESH_WAIT_S", 0.5)
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	conversation = store.create("Le site")
	conversation.runner, conversation.session, conversation.cwd = "pc", "s1", "D:/dev/site"
	store.save(conversation)
	store.add_event(conversation.id, "prompt", {"text": "Refais le menu."})
	store.add_event(conversation.id, "reply", {"text": "Refait."})
	with (
		client.websocket_connect(f"/ws/client?token={phone}") as user,
		runner(client, pc) as on_pc,
		runner(client, server) as on_server,
	):
		user.send_json({"kind": "move", "conversation": conversation.id, "runner": "server"})
		assert receive_until(on_pc, "forget") == {"kind": "forget", "conversation": conversation.id}
		moved = receive_until(user, "conversation")
		assert (moved["runner"], moved["session"], moved["cwd"]) == ("server", "", "")
		user.send_json({"kind": "prompt", "conversation": conversation.id, "text": "Et le pied ?"})
		prompt = receive_until(on_server, "prompt")
		assert "User: Refais le menu.\nClaire: Refait." in prompt["history"]


def test_a_permission_asked_on_a_runner_is_answered_from_the_phone(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Pousse la branche."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		asked: JsonDict = {"kind": "event", "conversation": conversation, "event": {"kind": "asked", "request": "r1", "tool": "Bash"}}
		on_pc.send_json(asked)
		assert receive_until(user, "event", "asked")["request"] == "r1"
		verdict = {"kind": "verdict", "conversation": conversation, "request": "r1", "allowed": True, "answers": {"Which?": "Red"}}
		user.send_json(verdict)
		assert receive_until(on_pc, "verdict") == verdict

		events = client.get(f"/api/conversations/{conversation}/events", headers={"Authorization": f"Bearer {phone}"}).json()
		assert [event["kind"] for event in events] == ["prompt", "asked"]


def test_a_conversation_renamed_or_deleted_on_the_phone_is_too_on_its_runner(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le Bureau."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		user.send_json({"kind": "rename", "conversation": conversation, "title": "Rangement"})
		assert receive_until(on_pc, "rename") == {"kind": "rename", "conversation": conversation, "title": "Rangement"}
		assert [entry.title for entry in store.conversations()] == ["Rangement"]
		user.send_json({"kind": "delete", "conversation": conversation})
		assert receive_until(on_pc, "forget") == {"kind": "forget", "conversation": conversation}
		assert receive_until(user, "deleted") == {"kind": "deleted", "conversation": conversation}
	assert store.conversation(conversation) is None
	assert store.events(conversation) == []


def test_a_prompt_sent_during_a_turn_waits_until_its_next_step_and_may_be_cancelled(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le projet."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Oublie ça."})
		first = receive_until(user, "queue")["items"]
		assert [item["text"] for item in first] == ["Oublie ça."]
		user.send_json({"kind": "unqueue", "conversation": conversation, "id": first[0]["id"]})
		assert receive_until(user, "queue")["items"] == []

		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et lance les tests."})
		assert [item["text"] for item in receive_until(user, "queue")["items"]] == ["Et lance les tests."]
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "tool", "tool": "Bash", "input": {}}})
		assert receive_until(on_pc, "prompt")["text"] == "Et lance les tests."
		assert receive_until(user, "queue")["items"] == []

		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "reply", "text": "Fait."}})
		receive_until(user, "event", "reply")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Merci."})
		assert receive_until(on_pc, "prompt")["text"] == "Merci."


def test_a_prompt_said_to_the_pc_during_a_turn_waits_and_may_be_cancelled(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({"kind": "adopt", "conversation": "voice-1", "title": "Le projet"})
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "event": {"kind": "prompt", "text": "Lance les tests."}})
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "event": {"kind": "waiting", "text": "Oublie.", "key": 1}})
		cancelled = receive_until(user, "queue")["items"][0]
		user.send_json({"kind": "unqueue", "conversation": "voice-1", "id": cancelled["id"]})
		assert receive_until(on_pc, "unqueue") == {"kind": "unqueue", "conversation": "voice-1", "key": 1}
		assert receive_until(user, "queue")["items"] == []

		waiting = {"kind": "waiting", "text": "Et la couverture ?", "key": 2}
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "event": waiting})
		items = receive_until(user, "queue")["items"]
		assert [(item["text"], item["held"]) for item in items] == [("Et la couverture ?", True)]

		on_pc.send_json({"kind": "event", "conversation": "voice-1", "event": {"kind": "prompt", "text": "Et la couverture ?"}})
		assert receive_until(user, "queue")["items"] == []
	assert [event["kind"] for event in store.events("voice-1")] == ["prompt", "prompt"]


def test_a_turn_stopped_on_the_phone_reaches_its_runner_and_drops_the_queue(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le projet."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Puis lance les tests."})
		assert len(receive_until(user, "queue")["items"]) == 1
		user.send_json({"kind": "stop", "conversation": conversation})
		assert receive_until(user, "queue")["items"] == []
		assert receive_until(on_pc, "stop") == {"kind": "stop", "conversation": conversation}


def test_send_now_interrupts_the_turn_and_everything_that_waited_for_it_follows(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le projet."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		# One said to the PC, which drops it as it stops, and one sent from the phone
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "waiting", "text": "Sans push.", "key": 1}})
		receive_until(user, "queue")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et lance les tests."})
		receive_until(user, "queue")

		user.send_json({"kind": "send_now", "conversation": conversation})
		assert receive_until(on_pc, "stop") == {"kind": "stop", "conversation": conversation}
		# A step the turn tells before it stops takes nothing
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "said", "text": "Je range."}})
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "failed", "text": "stopped"}})
		told: list[str] = []
		while (message := user.receive_json())["kind"] != "queue" or message["items"]:
			told.append(message.get("event", {}).get("kind", ""))
		assert "failed" in told
		assert [receive_until(on_pc, "prompt")["text"] for _ in range(2)] == ["Sans push.", "Et lance les tests."]


def test_a_command_left_to_run_lets_the_turn_take_what_waited_for_it_at_once(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le projet."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et lance les tests."})
		receive_until(user, "queue")

		user.send_json({"kind": "background", "conversation": conversation})
		assert receive_until(on_pc, "background") == {"kind": "background", "conversation": conversation}
		assert receive_until(on_pc, "prompt")["text"] == "Et lance les tests."
		assert receive_until(user, "queue")["items"] == []


def test_the_queue_of_a_runner_that_went_away_waits_for_it_instead_of_moving_the_conversation(
	store: Store, client: TestClient,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server):
		with runner(client, pc) as on_pc:
			user.send_json({"kind": "prompt", "conversation": "", "text": "Range le projet."})
			conversation = receive_until(on_pc, "prompt")["conversation"]
			user.send_json({"kind": "prompt", "conversation": conversation, "text": "Puis lance les tests."})
			receive_until(user, "queue")
		# The PC's arrival may be told after the queue: wait for the list it left
		while receive_until(user, "runners")["runners"] != ["server"]:
			pass
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Et la couverture ?"})
		receive_until(user, "queue")

		with runner(client, pc) as on_pc:
			assert receive_until(on_pc, "prompt")["text"] == "Puis lance les tests."
			assert receive_until(on_pc, "prompt")["text"] == "Et la couverture ?"
	assert store.conversations()[0].runner == "pc"


def test_the_end_of_a_turn_frees_the_conversation_even_once_it_went_to_another_runner(store: Store, client: TestClient) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	with (
		client.websocket_connect(f"/ws/client?token={phone}") as user,
		runner(client, server) as on_server,
		runner(client, pc) as on_pc,
	):
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le serveur.", "runner": "server"})
		conversation = receive_until(on_server, "prompt")["conversation"]
		moved = store.conversation(conversation)
		assert moved is not None
		moved.runner = "pc"
		store.save(moved)
		on_server.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "reply", "text": "Rangé."}})
		assert receive_until(user, "event", "reply")["text"] == "Rangé."
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Merci."})
		assert receive_until(on_pc, "prompt")["text"] == "Merci."


def test_a_prompt_with_no_runner_connected_is_answered_with_an_error(store: Store, client: TestClient) -> None:
	phone = store.pair("phone", "client")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Bonjour"})
		assert receive_until(user, "error")["text"] == "No runner is connected."


def test_a_malformed_message_of_a_client_is_skipped_and_a_client_that_leaves_is_forgotten(store: Store, tmp_path: Path) -> None:
	spoken: list[str] = []

	def speaker(text: str) -> bytes:
		spoken.append(text)
		return b"sound"

	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	for name in ("c1", "c2"):
		store.save(Conversation(id=name, runner="pc"))
	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml", speaker=speaker)
	with (
		TestClient(app, client=("127.0.0.1", 50000)) as client,
		runner(client, pc) as on_pc,
		client.websocket_connect(f"/ws/client?token={phone}") as stays,
	):
		stays.receive_json()
		stays.send_json({"kind": "speak", "conversation": "c2"})
		stays.send_json({"kind": "prompt", "conversation": "c2", "text": "Salut."})
		receive_until(on_pc, "prompt")
		with client.websocket_connect(f"/ws/client?token={phone}") as leaves:
			leaves.receive_json()
			leaves.send_text("[")
			leaves.send_json({"kind": "rename", "conversation": "nothing"})
			leaves.send_json({"kind": "speak", "conversation": "c1"})
			leaves.send_json({"kind": "prompt", "conversation": "c1", "text": "Bonjour"})
			assert receive_until(on_pc, "prompt")["text"] == "Bonjour"
		on_pc.send_json({"kind": "event", "conversation": "c1", "event": {"kind": "reply", "text": "Pour personne."}})
		on_pc.send_json({"kind": "event", "conversation": "c2", "event": {"kind": "reply", "text": "Pour celui qui reste."}})
		eventually(lambda: spoken, "the reply of the client that stays to be said")
		assert spoken == ["Pour celui qui reste."]


class DeadSocket:
	""" Stands in for the socket of a device that went away, or for a client that keeps what it is told. """

	def __init__(self, *, dead: bool) -> None:
		self.dead = dead
		self.sent: list[JsonDict] = []

	async def send_json(self, message: JsonDict) -> None:
		if self.dead:
			raise RuntimeError("Cannot call send once a close message has been sent.")
		self.sent.append(message)

	async def send_text(self, message: str) -> None:
		await self.send_json(json.loads(message))


def test_a_runner_whose_socket_died_is_not_sent_to_and_the_clients_are_told(store: Store, tmp_path: Path) -> None:
	hub = Hub(store, tmp_path / "machines.toml")
	phone = DeadSocket(dead=False)
	hub.runners["pc"] = cast(WebSocket, DeadSocket(dead=True))
	hub.clients.add(cast(WebSocket, phone))
	assert not asyncio.run(hub.send_runner("pc", to_runner.Stop(conversation="c1")))
	assert phone.sent == [{"kind": "error", "conversation": "c1", "text": "The pc runner is unreachable."}]


class ScriptedSocket(DeadSocket):
	""" A runner's socket that says what it is given one frame at a time, then goes away. """

	def __init__(self, frames: list[str]) -> None:
		super().__init__(dead=False)
		self.frames = frames

	async def accept(self, subprotocol: str | None = None) -> None:
		""" Nothing to accept: the hub's `serve` is called with the socket already open. """

	async def receive_text(self) -> str:
		if not self.frames:
			raise WebSocketDisconnect
		return self.frames.pop(0)


def test_a_frame_of_an_unknown_kind_or_type_or_missing_a_field_is_logged_and_dropped_and_the_next_one_is_still_followed(
	store: Store, tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
	hub, phone, held = Hub(store, tmp_path / "machines.toml"), DeadSocket(dead=False), store.create("Le site")
	held.runner = "pc"
	store.save(held)
	hub.clients.add(cast(WebSocket, phone))
	frames = [
		f'{{"kind": "teleport", "conversation": "{held.id}"}}',
		f'{{"kind": "event", "conversation": "{held.id}", "event": {{"kind": "levitate"}}}}',
		f'{{"kind": "event", "conversation": "{held.id}", "event": {{"kind": "reply"}}}}',
		"not even JSON",
		f'{{"kind": "event", "conversation": "{held.id}", "event": {{"kind": "reply", "text": "Toujours là."}}}}',
	]
	asyncio.run(runners.serve(hub, cast(WebSocket, ScriptedSocket(frames)), "pc"))
	assert caplog.text.count("Dropped a") == 4
	assert [message["event"]["text"] for message in phone.sent if message["kind"] == "event"] == ["Toujours là."]


def test_a_frame_of_a_client_of_an_unknown_kind_or_missing_a_field_or_of_a_wrong_type_is_logged_and_dropped_and_the_next_is_followed(
	store: Store, tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
	hub, held = Hub(store, tmp_path / "machines.toml"), store.create("Le site")
	frames = [
		f'{{"kind": "teleport", "conversation": "{held.id}"}}',
		f'{{"kind": "rename", "conversation": "{held.id}"}}',
		f'{{"kind": "rename", "conversation": "{held.id}", "title": 4}}',
		"not even JSON",
		f'{{"kind": "rename", "conversation": "{held.id}", "title": "Le palais"}}',
	]
	asyncio.run(clients.serve(hub, cast(WebSocket, ScriptedSocket(frames))))
	assert caplog.text.count("Dropped a") == 4
	assert store.conversations()[0].title == "Le palais"


def test_a_deleted_conversation_leaves_neither_its_pictures_nor_its_usage_nor_a_queue_that_brings_it_back(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	png = base64.b64encode(b"\x89PNG fake picture").decode()
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Et ça ?", "images": [{"type": "image/png", "data": png}]})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "usage", "input": 3, "context": 9000}})
		receive_until(user, "usage")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Puis range."})
		receive_until(user, "queue")
		(name,) = store.events(conversation)[0]["images"]
		assert store.image(name)
		user.send_json({"kind": "delete", "conversation": conversation})
		assert receive_until(on_pc, "forget")["conversation"] == conversation
		receive_until(user, "deleted")
		with client.websocket_connect(f"/ws/client?token={phone}") as later:
			hello = later.receive_json()
			assert (hello["busy"], hello["queues"]) == ([], {})
	assert store.image(name) is None
	assert store.usage(0)["conversations"] == []
	assert store.conversations() == []


def test_a_malformed_message_of_a_runner_is_skipped_without_cutting_it(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_text("[")
		on_pc.send_json({"kind": "event", "event": {"kind": "reply"}})
		on_pc.send_json({"kind": "event", "conversation": "missing", "event": {"kind": "session"}})
		user.send_json({"kind": "prompt", "conversation": "", "text": "Bonjour"})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "session"}})
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "reply", "text": "Salut."}})
		assert receive_until(user, "event", "reply")["text"] == "Salut."


def test_a_turn_stopped_on_the_phone_is_forgotten_once_its_runner_ends_it(store: Store, client: TestClient) -> None:
	phone, pc, terminal = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("pc-terminal", "terminal")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le projet."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		user.send_json({"kind": "stop", "conversation": conversation})
		receive_until(on_pc, "stop")
		on_pc.send_json({"kind": "event", "conversation": conversation, "event": {"kind": "failed", "text": "Stopped."}})
		receive_until(user, "event", "failed")
	tool = payload("PreToolUse", session_id=conversation, cwd="", tool_name="Bash", tool_input={})
	assert client.post("/api/hook/pc", json=tool, headers={"Authorization": f"Bearer {terminal}"}).status_code == 204


def test_the_model_and_effort_picked_for_a_conversation_reach_its_runner_but_never_during_a_turn(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	store.save(Conversation(id="c1", title="Menu", runner="pc"))
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "model", "conversation": "c1", "model": "haiku", "effort": "high & calc"})
		told = receive_until(on_pc, "model")
		assert (told["model"], told["effort"]) == ("haiku", "")
		assert receive_until(user, "conversation")["model"] == "haiku"

		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Salut."})
		sent = receive_until(on_pc, "prompt")
		assert (sent["model"], sent["effort"]) == ("haiku", "")
		receive_until(user, "conversation")

		user.send_json({"kind": "model", "conversation": "c1", "model": "opus", "effort": "max"})
		assert receive_until(user, "conversation")["model"] == "opus"
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Encore."})
		receive_until(user, "queue")
		on_pc.send_json({"kind": "event", "conversation": "c1", "event": {"kind": "said", "text": "Patiente."}})
		on_pc.send_json({"kind": "event", "conversation": "c1", "event": {"kind": "reply", "text": "OK"}})
		receive_until(user, "event", "said")
		assert receive_until(user, "event")["event"]["kind"] == "reply"
		sent = on_pc.receive_json()
		# What the hub keeps of its copies is read on a thread, and told whenever it is
		while sent["kind"] in ("conversation", "copies"):
			sent = on_pc.receive_json()
		assert (sent["kind"], sent["model"], sent["effort"]) == ("prompt", "opus", "max")


def test_a_new_conversation_takes_the_model_and_effort_its_first_prompt_names(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		first: JsonDict = {"kind": "prompt", "conversation": "", "text": "Salut.", "runner": "pc"}
		user.send_json(first | {"model": "sonnet", "effort": "low"})
		sent = receive_until(on_pc, "prompt")
		assert (sent["model"], sent["effort"]) == ("sonnet", "low")
	assert [(entry.model, entry.effort) for entry in store.conversations()] == [("sonnet", "low")]


def test_only_the_requesting_phone_gets_the_login_challenge(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with (
		client.websocket_connect(f"/ws/client?token={phone}") as user,
		runner(client, pc) as on_pc,
		client.websocket_connect(f"/ws/client?token={phone}") as other,
	):
		other.receive_json()
		user.send_json({"kind": "sign_in", "runner": "pc", "engine": "codex", "name": "plus"})
		request = receive_until(on_pc, "sign_in")["request"]
		on_pc.send_json({"kind": "sign_in_status", "request": request, "status": "waiting", "code": "TEST-CODE"})
		assert receive_until(user, "sign_in_status")["code"] == "TEST-CODE"
		on_pc.send_json({"kind": "accounts", "names": ["plus"], "models": {"plus": ["gpt-6.3-astra"]}})
		assert other.receive_json()["kind"] == "accounts"
		user.send_json({"kind": "prompt", "conversation": "", "text": "Hi", "runner": "pc", "reviewer": "auto_review",
			"model": "gpt-6.3-astra", "effort": "high"})
		assert receive_until(on_pc, "prompt")["reviewer"] == "auto_review"
	assert store.conversations()[0].reviewer == "auto_review"

