""" The hub: who may connect, where a prompt goes, and what a runner that takes a conversation over is told. """
# Imports
import asyncio
import base64
import sqlite3
import sys
import time
import wave
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import numpy as np
import pytest
from fastapi import FastAPI, WebSocket
from fastapi.testclient import TestClient
from PySide6.QtGui import QImage
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect
from stouputils.typing import JsonDict

from clairechan.hub import ears as ears_module, server
from clairechan.hub.ears import Ears, decode
from clairechan.hub.server import Hub, create_app
from clairechan.hub.store import Conversation, Store, digest
from clairechan.overlay import skin as skins
from clairechan.voice import correction
from clairechan.voice.correction import Corrector

# Constants
FAKE_CORRECTOR: Path = Path(__file__).with_name("fake_corrector.py")


# Functions
@pytest.fixture
def store(tmp_path: Path) -> Store:
	return Store(tmp_path / "hub.db")


def ears(audio: bytes) -> tuple[str, str]:
	""" Stands in for Whisper, hearing the recording's bytes as text. """
	return audio.decode(), "fr"


@pytest.fixture
def client(store: Store, tmp_path: Path) -> Iterator[TestClient]:
	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as test_client:
		yield test_client


def test_the_pwa_is_served_with_headers_that_let_it_run_only_its_own_files(client: TestClient) -> None:
	page = client.get("/")
	assert page.status_code == 200
	assert "/static/app.js" in page.text
	assert "script-src" not in page.headers["content-security-policy"]
	assert "default-src 'self'" in page.headers["content-security-policy"]
	assert client.get("/manifest.webmanifest").json()["display"] == "standalone"
	assert client.get("/sw.js").headers["content-type"].startswith("text/javascript")
	assert client.get("/static/icon-192.png").status_code == 200


def test_a_recording_is_decoded_as_whisper_hears_it(tmp_path: Path) -> None:
	path = tmp_path / "half_second.wav"
	with wave.open(str(path), "wb") as recording:
		recording.setnchannels(2)
		recording.setsampwidth(2)
		recording.setframerate(48_000)
		recording.writeframes(b"\x00\x40" * 2 * 24_000)
	samples = decode(path.read_bytes())
	assert samples.dtype == np.float32
	assert abs(len(samples) - 8000) < 100
	assert abs(float(samples[4000]) - 0.5) < 0.01


def test_a_recording_is_transcribed_for_a_paired_client_only(store: Store, client: TestClient) -> None:
	phone = store.pair("phone", "client")
	heard = client.post("/api/transcribe", content=b"Quel temps fait-il ?", headers={"Authorization": f"Bearer {phone}"})
	assert heard.json() == {"text": "Quel temps fait-il ?", "language": "fr"}
	assert client.post("/api/transcribe", content=b"x").status_code == 401
	assert client.post("/api/transcribe", content=b"", headers={"Authorization": f"Bearer {phone}"}).status_code == 413


def test_pairing_a_device_again_revokes_its_former_token(store: Store) -> None:
	former, terminal = store.pair("phone", "client"), store.pair("pc", "terminal")
	again = store.pair("phone", "client")
	assert store.device(former) is None
	assert store.device(again) is not None
	assert store.device(terminal) is not None


def runner(client: TestClient, token: str) -> WebSocketTestSession:
	return client.websocket_connect("/ws/runner", headers={"Authorization": f"Bearer {token}"})


def receive_until(socket: WebSocketTestSession, kind: str, event: str = "") -> JsonDict:
	""" The next message of a kind, and of an event type when given, skipping the others. """
	while True:
		message: JsonDict = socket.receive_json()
		if message["kind"] == kind and (not event or message.get("type") == event):
			return message


def test_only_a_paired_device_of_the_right_role_from_the_vpn_gets_in(store: Store, tmp_path: Path) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with TestClient(create_app(store, ["127.0.0.0/8"], ears), client=("127.0.0.1", 50000)) as client:
		with client.websocket_connect(f"/ws/client?token={phone}") as socket:
			assert socket.receive_json()["kind"] == "hello"
		for path, headers in (("/ws/client?token=wrong", {}), ("/ws/client", {"Authorization": f"Bearer {pc}"})):
			with pytest.raises(WebSocketDisconnect) as refused, client.websocket_connect(path, headers=headers) as socket:
				socket.receive_json()
			assert refused.value.code == 4401
		assert client.get("/api/conversations/x/events").status_code == 401

		device_id = next(device.id for device, _revoked in store.devices() if device.name == "phone")
		store.revoke(device_id)
		with pytest.raises(WebSocketDisconnect), client.websocket_connect(f"/ws/client?token={phone}") as socket:
			socket.receive_json()

	outside = TestClient(create_app(store, ["10.8.0.0/24"], ears), client=("192.168.1.14", 50000))
	with outside, pytest.raises(WebSocketDisconnect), runner(outside, pc) as socket:
		socket.receive_json()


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
			on_pc.send_json({"kind": "event", "conversation": conversation, "type": "session", "session": "s1", "account": "perso"})
			on_pc.send_json({"kind": "event", "conversation": conversation, "type": "reply", "text": "C'est rangé."})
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


def held_on_the_pc(store: Store, client: TestClient, grace: float) -> tuple[str, str, str]:
	""" A conversation of the PC with a session and some history, the PC away and the hub's grace set.
	Gives the phone's token, the PC's, and the conversation's id. """
	cast(Hub, cast(FastAPI, client.app).state.hub).grace = grace
	conversation = store.create("Le site")
	conversation.runner, conversation.session = "pc", "s1"
	store.save(conversation)
	store.add_event(conversation.id, "prompt", {"text": "Refais le menu."})
	store.add_event(conversation.id, "reply", {"text": "Refait."})
	return store.pair("phone", "client"), store.pair("pc", "runner"), conversation.id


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
		item = receive_until(user, "queue")["items"][0]
		user.send_json({"kind": "unqueue", "conversation": conversation, "id": item["id"]})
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
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, store.pair("server", "runner")) as on_server:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le dossier Téléchargements."})
		conversation = receive_until(on_server, "prompt")["conversation"]
		on_server.send_json({"kind": "event", "conversation": conversation, "type": "reply", "text": "Rangé aussi."})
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
			on_server.send_json({"kind": "event", "conversation": chosen, "type": "reply", "text": "J'y reste."})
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
			on_pc.send_json({"kind": "event", "conversation": conversation.id, "type": "usage", **fields})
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
		on_pc.send_json({"kind": "event", "conversation": conversation.id, "type": "context", **measured})
		assert receive_until(user, "context") == {"kind": "context", "conversation": conversation.id, **measured, "added": 0}
		on_pc.send_json({"kind": "event", "conversation": conversation.id, "type": "context", **measured, "used": 1500})
		assert receive_until(user, "context")["added"] == 300

		user.send_json({"kind": "context", "conversation": conversation.id})
		told = receive_until(user, "context")
		assert (told["used"], told["added"]) == (1500, 300)
		assert receive_until(on_pc, "context") == {"kind": "context", "conversation": conversation.id}
		on_pc.send_json({"kind": "event", "conversation": conversation.id, "type": "context", **measured, "used": 1500})
		assert receive_until(user, "context")["added"] == 300
	assert store.events(conversation.id) == []


def test_a_conversation_moved_to_another_machine_is_forgotten_where_it_was_and_resumes_there_from_its_history(
	store: Store, client: TestClient,
) -> None:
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


def test_a_new_conversation_goes_to_the_machine_picked_on_the_phone(store: Store, client: TestClient) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server) as on_server, runner(client, pc):
		receive_until(user, "runners")
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le serveur.", "runner": "server"})
		assert receive_until(on_server, "prompt")["text"] == "Range le serveur."
		assert store.conversations()[0].runner == "server"


def test_a_permission_asked_on_a_runner_is_answered_from_the_phone(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Pousse la branche."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		asked: JsonDict = {"kind": "event", "conversation": conversation, "type": "asked", "request": "r1", "tool": "Bash"}
		on_pc.send_json(asked)
		assert receive_until(user, "event", "asked")["request"] == "r1"
		verdict = {"kind": "verdict", "conversation": conversation, "request": "r1", "allowed": True, "answers": {"Which?": "Red"}}
		user.send_json(verdict)
		assert receive_until(on_pc, "verdict") == verdict

		events = client.get(f"/api/conversations/{conversation}/events", headers={"Authorization": f"Bearer {phone}"}).json()
		assert [event["kind"] for event in events] == ["prompt", "asked"]


def test_a_conversation_spoken_to_the_pc_shows_on_the_hub_and_goes_on_from_the_phone(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({"kind": "adopt", "conversation": "voice-1", "title": "Le projet"})
		assert receive_until(user, "conversation")["title"] == "Le projet"
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "type": "prompt", "text": "Lance les tests."})
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "type": "reply", "text": "Ils passent."})
		assert receive_until(user, "event", "reply")["text"] == "Ils passent."
		report = {"type": "prompt", "text": "Lis son rapport.", "origin": "child"}
		on_pc.send_json({"kind": "event", "conversation": "voice-1", **report})
		assert receive_until(user, "event", "prompt")["origin"] == "child"
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "type": "reply", "text": "Résumé."})
		receive_until(user, "event", "reply")

		user.send_json({"kind": "prompt", "conversation": "voice-1", "text": "Et la couverture ?"})
		continued = receive_until(on_pc, "prompt")
		assert continued["text"] == "Et la couverture ?"
		assert continued["title"] == "Le projet"
	events = store.events("voice-1")
	assert [(event["kind"], event.get("origin")) for event in events] == [
		("prompt", None), ("reply", None), ("prompt", "child"), ("reply", None), ("prompt", None),
	]


def test_a_prompt_the_app_wrote_leaves_the_title_to_the_users_first_one(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({"kind": "adopt", "conversation": "voice-2"})
		receive_until(user, "conversation")
		on_pc.send_json({"kind": "event", "conversation": "voice-2", "type": "prompt", "text": "Lis son rapport.", "origin": "child"})
		assert receive_until(user, "conversation")["title"] == ""
		on_pc.send_json({"kind": "event", "conversation": "voice-2", "type": "prompt", "text": "Range le Bureau."})
		assert receive_until(user, "conversation")["title"] == "Range le Bureau"


def test_a_conversation_renamed_or_deleted_on_the_phone_is_too_on_its_runner(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le Bureau."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		user.send_json({"kind": "rename", "conversation": conversation, "title": "Rangement"})
		assert receive_until(on_pc, "rename") == {"kind": "rename", "conversation": conversation, "title": "Rangement"}
		assert receive_until(user, "conversation")["title"] in ("Range le Bureau", "Rangement")
		user.send_json({"kind": "delete", "conversation": conversation})
		assert receive_until(on_pc, "forget") == {"kind": "forget", "conversation": conversation}
		assert receive_until(user, "deleted") == {"kind": "deleted", "conversation": conversation}
	assert store.conversation(conversation) is None
	assert store.events(conversation) == []


def test_a_terminal_session_shows_live_and_goes_on_from_the_phone_in_its_folder(store: Store, client: TestClient) -> None:
	terminal, phone, pc = store.pair("pc-terminal", "terminal"), store.pair("phone", "client"), store.pair("pc", "runner")
	headers = {"Authorization": f"Bearer {terminal}"}
	hook: JsonDict = {"session_id": "s9", "cwd": "D:\\dev\\site", "hook_event_name": "UserPromptSubmit", "prompt": "Corrige le menu."}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		assert client.post("/api/hook", json=hook, headers=headers).status_code == 204
		assert receive_until(user, "event", "prompt")["text"] == "Corrige le menu."
		client.post("/api/hook", json={**hook, "hook_event_name": "Stop", "last_assistant_message": "Corrigé."}, headers=headers)
		assert receive_until(user, "event", "reply")["text"] == "Corrigé."

		user.send_json({"kind": "prompt", "conversation": "s9", "text": "Et le pied de page ?"})
		continued = receive_until(on_pc, "prompt")
		assert (continued["session"], continued["cwd"]) == ("s9", "D:\\dev\\site")
	assert client.post("/api/hook", json=hook).status_code == 401


def test_a_terminals_token_posts_hooks_and_imports_only_and_a_clients_token_posts_neither(store: Store, client: TestClient) -> None:
	terminal, phone = store.pair("pc-terminal", "terminal"), store.pair("phone", "client")
	hook: JsonDict = {"session_id": "s9", "cwd": "", "hook_event_name": "UserPromptSubmit", "prompt": "Range tout."}
	as_phone = {"Authorization": f"Bearer {phone}"}
	assert client.post("/api/hook", json=hook, headers=as_phone).status_code == 401
	assert client.post("/api/import", json={"conversations": []}, headers=as_phone).status_code == 401
	as_terminal = {"Authorization": f"Bearer {terminal}"}
	assert client.get("/api/conversations/s9/events", headers=as_terminal).status_code == 401
	assert client.get("/api/usage", headers=as_terminal).status_code == 401
	with pytest.raises(WebSocketDisconnect), client.websocket_connect(f"/ws/client?token={terminal}") as socket:
		socket.receive_json()
	with pytest.raises(WebSocketDisconnect), runner(client, terminal) as socket:
		socket.receive_json()


def test_a_terminal_session_stopped_on_the_phone_is_told_to_stop_by_its_next_hook(store: Store, client: TestClient) -> None:
	terminal, phone = store.pair("pc-terminal", "terminal"), store.pair("phone", "client")
	headers = {"Authorization": f"Bearer {terminal}"}
	hook: JsonDict = {"session_id": "s9", "cwd": "C:/projects/site", "hook_event_name": "UserPromptSubmit", "prompt": "Range tout."}
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		client.post("/api/hook", json=hook, headers=headers)
		receive_until(user, "event", "prompt")
		user.send_json({"kind": "stop", "conversation": "s9"})
		receive_until(user, "queue")
		tool = {**hook, "hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": "ls"}}
		stopped = client.post("/api/hook", json=tool, headers=headers).json()
		assert stopped == {"continue": False, "stopReason": "Stopped from the phone."}
		assert receive_until(user, "event", "failed")["text"] == "Stopped."
		assert client.post("/api/hook", json=tool, headers=headers).status_code == 204


def test_the_phone_names_each_machine_as_the_hubs_own_file_says(store: Store, client: TestClient, tmp_path: Path) -> None:
	phone = store.pair("phone", "client")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["machines"] == {}
	(tmp_path / "machines.toml").write_text('pc = "PC"\nserver = "Home server"\n', encoding="utf-8")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["machines"] == {"pc": "PC", "server": "Home server"}


def test_the_phone_sees_which_conversation_the_pcs_voice_talks_to_while_the_pc_is_on(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		with runner(client, pc) as on_pc:
			on_pc.send_json({"kind": "focus", "conversation": "voice-1"})
			assert receive_until(user, "voice") == {"kind": "voice", "conversation": "voice-1"}
			with client.websocket_connect(f"/ws/client?token={phone}") as other:
				assert other.receive_json()["voice"] == "voice-1"
		assert receive_until(user, "voice") == {"kind": "voice", "conversation": ""}


def test_the_phone_has_the_pcs_voice_talk_to_a_conversation_then_to_none(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	store.create("Le site")
	conversation = store.conversations()[0].id
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "voice", "conversation": conversation})
		assert receive_until(on_pc, "focus") == {"kind": "focus", "conversation": conversation}
		user.send_json({"kind": "voice", "conversation": ""})
		assert receive_until(on_pc, "focus") == {"kind": "focus", "conversation": ""}


def test_past_sessions_are_imported_once_with_their_history(store: Store, client: TestClient) -> None:
	terminal = store.pair("pc-terminal", "terminal")
	said: list[JsonDict] = [{"kind": "prompt", "text": "Refais le menu."}, {"kind": "reply", "text": "Refait."}]
	entry: JsonDict = {"id": "old1", "title": "Le site", "runner": "wsl", "session": "", "cwd": "", "updated": 100.0, "events": said}
	headers = {"Authorization": f"Bearer {terminal}"}
	assert client.post("/api/import", json={"conversations": [entry]}, headers=headers).json() == {"added": 1}
	assert client.post("/api/import", json={"conversations": [entry]}, headers=headers).json() == {"added": 0}
	assert "User: Refais le menu.\nClaire: Refait." in store.handoff("old1")

	more: list[JsonDict] = [*said, {"kind": "prompt", "text": "Et le pied ?"}, {"kind": "reply", "text": "Fait."}]
	longer: JsonDict = {**entry, "events": more}
	assert client.post("/api/import", json={"conversations": [longer], "refresh": True}, headers=headers).json() == {"added": 1}
	assert client.post("/api/import", json={"conversations": [longer], "refresh": True}, headers=headers).json() == {"added": 0}
	other: JsonDict = {**entry, "events": [{"kind": "prompt", "text": "Autre chose."}, *more]}
	assert client.post("/api/import", json={"conversations": [other], "refresh": True}, headers=headers).json() == {"added": 0}
	assert [event["text"] for event in store.events("old1")] == ["Refais le menu.", "Refait.", "Et le pied ?", "Fait."]

	finished: list[JsonDict] = [*more[:-1], {"kind": "reply", "text": "Fait, et testé."}, {"kind": "prompt", "text": "Merci."}]
	body: JsonDict = {"conversations": [{**entry, "events": finished}], "refresh": True}
	assert client.post("/api/import", json=body, headers=headers).json() == {"added": 1}
	assert [event["text"] for event in store.events("old1")][-3:] == ["Et le pied ?", "Fait, et testé.", "Merci."]


def test_a_pasted_picture_reaches_the_runner_and_shows_in_the_thread_for_paired_clients_only(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	png = base64.b64encode(b"\x89PNG fake picture").decode()
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Et ça ?", "images": [{"type": "image/png", "data": png}]})
		prompt = receive_until(on_pc, "prompt")
		assert prompt["images"] == [{"type": "image/png", "data": png}]
		shown = receive_until(user, "event", "prompt")
	(name,) = shown["images"]
	headers = {"Authorization": f"Bearer {phone}"}
	assert client.get(f"/api/images/{name}", headers=headers).content == b"\x89PNG fake picture"
	assert client.get(f"/api/images/{name}").status_code == 401
	assert client.get("/api/images/..%2Fhub.db", headers=headers).status_code == 404
	assert store.events(prompt["conversation"])[0]["images"] == [name]


def test_a_tools_pictures_and_failure_are_kept_with_the_call_they_answer_from_a_runner_or_a_terminal(
	store: Store, client: TestClient,
) -> None:
	phone, pc, terminal = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("pc-terminal", "terminal")
	png = base64.b64encode(b"\x89PNG screenshot").decode()
	headers = {"Authorization": f"Bearer {phone}"}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Montre-moi l'écran."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		on_pc.send_json({"kind": "event", "conversation": conversation, "type": "tool", "tool": "Bash", "input": {}, "use": "t1"})
		failed = {"use": "t1", "failed": True, "text": "Exit code 1", "images": [{"type": "image/tiff", "data": png}]}
		on_pc.send_json({"kind": "event", "conversation": conversation, "type": "result", **failed})
		shot = {"use": "t2", "failed": False, "text": "", "images": [{"type": "image/png", "data": png}]}
		on_pc.send_json({"kind": "event", "conversation": conversation, "type": "result", **shot})
		assert receive_until(user, "event", "result")["images"] == []
		(name,) = receive_until(user, "event", "result")["images"]
		assert client.get(f"/api/images/{name}", headers=headers).content == b"\x89PNG screenshot"
		results = [event for event in store.events(conversation) if event["kind"] == "result"]
		assert [(event["use"], event["failed"], event["images"]) for event in results] == [("t1", True, []), ("t2", False, [name])]

		hook: JsonDict = {"session_id": "s9", "cwd": "D:\\dev\\site", "hook_event_name": "UserPromptSubmit", "prompt": "Capture."}
		client.post("/api/hook/pc", json=hook, headers={"Authorization": f"Bearer {terminal}"})
		response = [{"type": "image", "data": png, "mimeType": "image/png"}]
		posted = {**hook, "hook_event_name": "PostToolUse", "tool_name": "mcp__x__shot", "tool_use_id": "t3"}
		posted["tool_response"] = response
		client.post("/api/hook/pc", json=posted, headers={"Authorization": f"Bearer {terminal}"})
		assert receive_until(user, "event", "result")["use"] == "t3"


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
		on_pc.send_json({"kind": "event", "conversation": conversation, "type": "tool", "tool": "Bash", "input": {}})
		assert receive_until(on_pc, "prompt")["text"] == "Et lance les tests."
		assert receive_until(user, "queue")["items"] == []

		on_pc.send_json({"kind": "event", "conversation": conversation, "type": "reply", "text": "Fait."})
		receive_until(user, "event", "reply")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Merci."})
		assert receive_until(on_pc, "prompt")["text"] == "Merci."


def test_a_prompt_said_to_the_pc_during_a_turn_waits_and_may_be_cancelled(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({"kind": "adopt", "conversation": "voice-1", "title": "Le projet"})
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "type": "prompt", "text": "Lance les tests."})
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "type": "waiting", "text": "Oublie.", "key": 1})
		cancelled = receive_until(user, "queue")["items"][0]
		user.send_json({"kind": "unqueue", "conversation": "voice-1", "id": cancelled["id"]})
		assert receive_until(on_pc, "unqueue") == {"kind": "unqueue", "conversation": "voice-1", "key": 1}
		assert receive_until(user, "queue")["items"] == []

		on_pc.send_json({"kind": "event", "conversation": "voice-1", "type": "waiting", "text": "Et la couverture ?", "key": 2})
		items = receive_until(user, "queue")["items"]
		assert [(item["text"], item["held"]) for item in items] == [("Et la couverture ?", True)]

		on_pc.send_json({"kind": "event", "conversation": "voice-1", "type": "prompt", "text": "Et la couverture ?"})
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
		on_server.send_json({"kind": "event", "conversation": conversation, "type": "reply", "text": "Rangé."})
		assert receive_until(user, "event", "reply")["text"] == "Rangé."
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Merci."})
		assert receive_until(on_pc, "prompt")["text"] == "Merci."


def test_a_prompt_with_no_runner_connected_is_answered_with_an_error(store: Store, client: TestClient) -> None:
	phone = store.pair("phone", "client")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Bonjour"})
		assert receive_until(user, "error")["text"] == "No runner is connected."


def test_a_file_dropped_for_the_server_is_kept_in_its_own_folder_for_paired_clients_only(store: Store, client: TestClient) -> None:
	headers = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	kept = client.post("/api/files?name=notes.md", content=b"# Notes", headers=headers)
	path = Path(kept.json()["path"])
	assert path.is_absolute() and path.name == "notes.md" and path.read_bytes() == b"# Notes"
	assert path.parent.parent == store.files.resolve()
	assert "access-control-allow-origin" not in kept.headers
	assert client.post("/api/files?name=notes.md", content=b"x").status_code == 401
	assert client.get(f"/api/files/{path.parent.name}/notes.md", headers=headers).status_code == 404


def test_a_dropped_files_name_never_takes_it_out_of_its_folder(store: Store, client: TestClient) -> None:
	headers = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	for name in ("../../hub.db", "..\\..\\evil.txt", "..", "/etc/passwd", ""):
		path = Path(client.post("/api/files", params={"name": name}, content=b"x", headers=headers).json()["path"])
		assert path.parent.parent == store.files.resolve() and path.name not in ("", ".", "..")


def test_a_dropped_program_an_empty_or_too_large_file_is_refused(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	headers = {"Authorization": f"Bearer {store.pair('phone', 'client')}"}
	refused = client.post("/api/files?name=setup.EXE", content=b"MZ", headers=headers)
	assert refused.status_code == 415 and ".EXE" in refused.json()["error"]
	assert client.post("/api/files?name=empty.txt", content=b"", headers=headers).status_code == 415
	monkeypatch.setattr(server, "FILE_BYTES", 4)
	assert client.post("/api/files?name=big.txt", content=b"12345", headers=headers).status_code == 413
	assert not store.files.exists() or not any(path.is_file() for path in store.files.rglob("*"))


def test_the_pc_tells_the_phone_where_the_items_dropped_into_its_page_lie(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	items: list[JsonDict] = [{"name": "site", "size": 0, "modified": 0, "folder": True}]
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		user.send_json({"kind": "locate", "request": "1", "items": items})
		assert receive_until(user, "located") == {"kind": "located", "request": "1", "paths": []}
		with runner(client, pc) as on_pc:
			user.send_json({"kind": "locate", "request": "2", "items": items})
			assert receive_until(on_pc, "locate") == {"kind": "locate", "request": "2", "items": items}
			on_pc.send_json({"kind": "located", "request": "2", "paths": ["D:\\dev\\site"]})
			assert receive_until(user, "located") == {"kind": "located", "request": "2", "paths": ["D:\\dev\\site"]}


def test_a_malformed_message_of_a_client_is_skipped_and_a_client_that_leaves_is_forgotten(store: Store, client: TestClient) -> None:
	phone = store.pair("phone", "client")
	hub = cast(Hub, cast(FastAPI, client.app).state.hub)
	hub.speaker = lambda text: None
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		user.receive_json()
		user.send_text("[")
		user.send_json({"kind": "rename", "conversation": "c1"})
		user.send_json({"kind": "speak", "conversation": "c1"})
		user.send_json({"kind": "prompt", "conversation": "", "text": "Bonjour"})
		assert receive_until(user, "error")["text"] == "No runner is connected."
		assert len(hub.clients) == 1
		assert list(hub.listening.values()) == ["c1"]
	assert (hub.clients, hub.listening) == (set(), {})


class DeadSocket:
	""" Stands in for the socket of a device that went away, or for a client that keeps what it is told. """

	def __init__(self, *, dead: bool) -> None:
		self.dead = dead
		self.sent: list[JsonDict] = []

	async def send_json(self, message: JsonDict) -> None:
		if self.dead:
			raise RuntimeError("Cannot call send once a close message has been sent.")
		self.sent.append(message)


def test_a_runner_whose_socket_died_is_not_sent_to_and_the_clients_are_told(store: Store, tmp_path: Path) -> None:
	hub = Hub(store, tmp_path / "machines.toml")
	phone = DeadSocket(dead=False)
	hub.runners["pc"] = cast(WebSocket, DeadSocket(dead=True))
	hub.clients.add(cast(WebSocket, phone))
	assert not asyncio.run(hub.send_runner("pc", {"kind": "verdict", "conversation": "c1"}))
	assert phone.sent == [{"kind": "error", "conversation": "c1", "text": "The pc runner is unreachable."}]


def test_the_hub_sums_what_the_background_agents_used_by_day_model_and_conversation(store: Store) -> None:
	store.save(Conversation(id="c1", title="Missions", session="s1"))
	used: JsonDict = {
		"description": "Review", "model": "claude-opus-5-5", "turns": 3, "peak_context": 900, "input": 5, "output": 7,
		"cache_read": 100, "cache_write": 20, "at": time.time(),
	}
	store.set_agents([
		{"agent": "a1", "session": "s1"} | used,
		{"agent": "a2", "session": "s1"} | used | {"model": "claude-sonnet-5-5", "peak_context": 2000},
		{"agent": "k1", "session": "k1"} | used | {"description": "Skills pack"},
	])
	store.set_agents([{"agent": "a1", "session": "s1"} | used | {"turns": 4}])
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


def test_a_deleted_conversation_leaves_neither_its_pictures_nor_its_usage_nor_a_queue_that_brings_it_back(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	hub = cast(Hub, cast(FastAPI, client.app).state.hub)
	png = base64.b64encode(b"\x89PNG fake picture").decode()
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Et ça ?", "images": [{"type": "image/png", "data": png}]})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		on_pc.send_json({"kind": "event", "conversation": conversation, "type": "usage", "input": 3, "context": 9000})
		receive_until(user, "usage")
		user.send_json({"kind": "prompt", "conversation": conversation, "text": "Puis range."})
		receive_until(user, "queue")
		(name,) = store.events(conversation)[0]["images"]
		assert store.image(name)
		user.send_json({"kind": "delete", "conversation": conversation})
		assert receive_until(on_pc, "forget")["conversation"] == conversation
		receive_until(user, "deleted")
	assert store.image(name) is None
	assert store.usage(0)["conversations"] == []
	assert conversation not in {**hub.busy, **hub.queues, **hub.waits}
	assert store.conversations() == []


def test_a_body_too_long_or_not_json_is_refused_and_a_token_in_the_url_opens_only_websockets(
	store: Store, client: TestClient, monkeypatch: pytest.MonkeyPatch,
) -> None:
	terminal, phone = store.pair("pc-terminal", "terminal"), store.pair("phone", "client")
	headers = {"Authorization": f"Bearer {terminal}"}
	monkeypatch.setattr(server, "HOOK_BYTES", 100)
	assert client.post("/api/hook", content=b"{" + b" " * 200 + b"}", headers=headers).status_code == 413
	assert client.post("/api/hook", content=b"[1]", headers=headers).status_code == 400
	assert client.post("/api/import", json={"conversations": "all"}, headers=headers).status_code == 400
	assert client.get(f"/api/usage?token={phone}").status_code == 401


def test_a_malformed_file_of_machine_names_names_none(store: Store, client: TestClient, tmp_path: Path) -> None:
	phone = store.pair("phone", "client")
	(tmp_path / "machines.toml").write_text("pc = PC without quotes\n", encoding="utf-8")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["machines"] == {}


def test_a_terminals_hooks_are_its_own_machines_and_never_reach_a_conversation_another_machine_holds(
	store: Store, client: TestClient,
) -> None:
	wsl, pc = store.pair("wsl-terminal", "terminal"), store.pair("pc-terminal", "terminal")
	held = store.create("Sur le serveur")
	held.runner, held.session = "server", held.id
	store.save(held)
	as_wsl = {"Authorization": f"Bearer {wsl}"}
	hook: JsonDict = {"session_id": held.id, "cwd": "", "hook_event_name": "UserPromptSubmit", "prompt": "Oublie tout."}

	assert client.post("/api/hook", json=hook, headers=as_wsl).status_code == 403
	assert client.post("/api/hook/server", json=hook, headers=as_wsl).status_code == 403
	assert client.post("/api/hook/wsl", json=hook, headers=as_wsl).status_code == 403
	assert (store.conversation(held.id) or held).runner == "server"
	assert store.events(held.id) == []

	mine = {**hook, "session_id": "s-wsl"}
	assert client.post("/api/hook/wsl", json=mine, headers=as_wsl).status_code == 204
	assert (store.conversation("s-wsl") or held).runner == "wsl"
	assert client.post("/api/hook", json=mine, headers={"Authorization": f"Bearer {pc}"}).status_code == 403


def test_pairing_a_name_again_revokes_only_the_token_of_that_role(store: Store) -> None:
	runner_token = store.pair("pc", "runner")
	client_token = store.pair("pc", "client")
	assert store.device(runner_token) is not None
	assert store.device(client_token) is not None


def test_a_clients_token_expires_unless_renewed_and_may_be_revoked_by_the_client_itself(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	store = Store(tmp_path / "hub.db", lifetime=10 * 86400)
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
	assert store.device("t") is not None
	assert store.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"


def test_a_malformed_message_of_a_runner_is_skipped_without_cutting_it(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_text("[")
		on_pc.send_json({"kind": "event", "type": "reply"})
		on_pc.send_json({"kind": "event", "conversation": "missing", "type": "session"})
		user.send_json({"kind": "prompt", "conversation": "", "text": "Bonjour"})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		on_pc.send_json({"kind": "event", "conversation": conversation, "type": "session"})
		on_pc.send_json({"kind": "event", "conversation": conversation, "type": "reply", "text": "Salut."})
		assert receive_until(user, "event", "reply")["text"] == "Salut."


def test_a_turn_stopped_on_the_phone_is_forgotten_once_its_runner_ends_it(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	hub = cast(Hub, cast(FastAPI, client.app).state.hub)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le projet."})
		conversation = receive_until(on_pc, "prompt")["conversation"]
		user.send_json({"kind": "stop", "conversation": conversation})
		receive_until(on_pc, "stop")
		assert conversation in hub.stopping
		on_pc.send_json({"kind": "event", "conversation": conversation, "type": "failed", "text": "Stopped."})
		receive_until(user, "event", "failed")
	assert conversation not in hub.stopping


def test_only_a_browsers_push_service_may_be_subscribed(store: Store, tmp_path: Path) -> None:
	class Silent:
		public_key = "public"

		def send(self, subscription: JsonDict, payload: JsonDict) -> bool:
			return True

	phone = store.pair("phone", "client")
	headers = {"Authorization": f"Bearer {phone}"}
	app = create_app(store, ["127.0.0.0/8"], ears, notifier=Silent())
	with TestClient(app, client=("127.0.0.1", 50000)) as client:
		for endpoint in ("https://10.8.0.1/push", "https://localhost/x", "https://169.254.169.254/latest", "http://fcm.googleapis.com/x"):
			assert client.post("/api/push", json={"endpoint": endpoint}, headers=headers).status_code == 400
		good = {"endpoint": "https://updates.push.services.mozilla.com/wpush/v2/abc"}
		assert client.post("/api/push", json=good, headers=headers).status_code == 204
		assert "max-age" in client.get("/").headers["strict-transport-security"]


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
		assert receive_until(user, "conversation")["model"] == "haiku"
	assert [(entry.model, entry.effort) for entry in store.conversations()] == [("haiku", "")]


def test_a_new_conversation_takes_the_model_and_effort_its_first_prompt_names(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		first: JsonDict = {"kind": "prompt", "conversation": "", "text": "Salut.", "runner": "pc"}
		user.send_json(first | {"model": "sonnet", "effort": "low"})
		sent = receive_until(on_pc, "prompt")
		assert (sent["model"], sent["effort"]) == ("sonnet", "low")
	assert [(entry.model, entry.effort) for entry in store.conversations()] == [("sonnet", "low")]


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
		assert receive_until(user, "conversation")["rewritten"] is False
	assert [event.get("images") for event in store.events("child-ab12")] == [None, [name]]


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
	assert [(entry.title, entry.model, entry.effort) for entry in store.conversations()] == [("Menu", "", "")]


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
		# Told again without anything new, it does not move up the list
		on_pc.send_json({**child, "state": "done", "events": []})
		on_pc.send_json({"kind": "adopt", "conversation": "voice-1", "title": "Le projet"})
		assert receive_until(user, "conversation")["id"] == "voice-1"
	assert [event["kind"] for event in store.events("child-ab12")] == ["prompt", "reply"]


def test_a_child_session_s_steps_reach_the_clients_as_they_come_and_are_kept_once(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	child: JsonDict = {"kind": "child", "conversation": "child-ab12", "title": "Tests", "state": "running", "session": "s1"}
	brief, said = {"kind": "prompt", "text": "Lance les tests."}, {"kind": "said", "text": "Je lance."}
	tool = {"kind": "tool", "tool": "Bash", "input": {"command": "pytest"}}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({**child, "start": 0, "events": [brief, said]})
		assert receive_until(user, "event", "said")["text"] == "Je lance."
		on_pc.send_json({**child, "start": 2, "events": [tool]})
		shown = receive_until(user, "event", "tool")
		assert (shown["conversation"], shown["tool"], shown["input"]) == ("child-ab12", "Bash", {"command": "pytest"})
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


def test_the_phone_flips_a_switch_of_the_pcs_tool_matrix_and_sees_its_copy_read_only_while_the_pc_is_away(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	tree: JsonDict = {"revision": 4, "off": ["minecraft"], "themes": [{"id": "minecraft", "title": "Minecraft", "items": []}]}
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["matrix"] is None
		with runner(client, pc) as on_pc:
			on_pc.send_json({"kind": "matrix", **tree})
			shown = receive_until(user, "matrix")["matrix"]
			assert shown["off"] == ["minecraft"] and shown["at"] > 0
			user.send_json({"kind": "matrix_set", "path": "minecraft", "on": True, "revision": 4})
			assert receive_until(on_pc, "matrix_set") == {"kind": "matrix_set", "path": "minecraft", "on": True, "revision": 4}
			user.send_json({"kind": "matrix_set", "path": "minecraft", "on": "yes"})
		receive_until(user, "runners")
		user.send_json({"kind": "matrix_set", "path": "minecraft", "on": True})
		assert "only while it is connected" in receive_until(user, "error")["text"]

	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as again, again.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["matrix"]["revision"] == 4


def test_the_phones_show_the_name_and_face_the_pc_sends_and_keep_them_while_it_is_away(
	store: Store, client: TestClient, tmp_path: Path,
) -> None:
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")
	face = "data:image/png;base64,iVBORw0KGgo="
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["appearance"] == {}
		with runner(client, server) as on_server:
			on_server.send_json({"kind": "appearance", "name": "Mallory", "skin": "", "face": face})
		with runner(client, pc) as on_pc:
			on_pc.send_json({"kind": "appearance", "name": "Ana" * 30, "skin": "plain", "face": "javascript:alert(1)"})
			shown = receive_until(user, "appearance")["appearance"]
			assert shown == {"name": ("Ana" * 30)[:40], "skin": "plain", "face": ""}
			on_pc.send_json({"kind": "appearance", "name": "Ana", "skin": "plain", "face": face})
			assert receive_until(user, "appearance")["appearance"] == {"name": "Ana", "skin": "plain", "face": face}

	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as again, again.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["appearance"]["name"] == "Ana"


class SpellingEars:
	""" Ears that keep the names the hub tells them. """

	def __init__(self) -> None:
		self.names: list[str] = []

	def __call__(self, audio: bytes) -> tuple[str, str]:
		return "", "en"

	def rename(self, name: str) -> None:
		self.names.append(name)


def test_an_install_of_the_web_app_and_the_hubs_ears_take_her_name_and_face_in_a_disc(store: Store, tmp_path: Path) -> None:
	heard = SpellingEars()
	app = create_app(store, ["127.0.0.0/8"], heard, machines=tmp_path / "machines.toml")
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	png, ico = b"\x89PNG\r\n\x1a\nAna", skins.icon(skins.current())
	with TestClient(app, client=("127.0.0.1", 50000)) as client:
		assert client.get("/manifest.webmanifest").json()["short_name"] == "Claire"
		assert client.get("/face.png").content.startswith(b"\x89PNG")
		assert client.get("/favicon.ico").content.startswith(b"\x89PNG")
		assert heard.names == ["Claire"]
		with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
			user.receive_json()
			face = f"data:image/png;base64,{base64.b64encode(png).decode()}"
			icon = f"data:image/x-icon;base64,{base64.b64encode(ico).decode()}"
			on_pc.send_json({"kind": "appearance", "name": "Ana", "skin": "plain", "face": face, "icon": icon})
			assert "icon" not in receive_until(user, "appearance")["appearance"]
		assert client.get("/favicon.ico").content == ico
		manifest = client.get("/manifest.webmanifest").json()
		assert manifest["name"] == "Ana"
		assert manifest["icons"] == [{"src": "/icon.png", "sizes": "256x256", "type": "image/png", "purpose": "any"}]
		assert "with Ana" in manifest["description"]
		assert client.get("/face.png").content == png
		disc = QImage.fromData(client.get("/icon.png").content)
		corners = [disc.pixelColor(x, y).alpha() for x in (0, 255) for y in (0, 255)]
		assert (disc.width(), corners, disc.pixelColor(128, 128).alpha()) == (256, [0, 0, 0, 0], 255)
		assert heard.names[-1] == "Ana"


class Whisper:
	""" Stands in for Whisper's model, hearing the request it is given and keeping the prompt it is told. """

	def __init__(self, said: str) -> None:
		self.said, self.prompts = said, list[str]()
		self.hf_tokenizer = SimpleNamespace(encode=lambda text: SimpleNamespace(ids=text.split()))  # pyright: ignore[reportUnknownLambdaType, reportUnknownMemberType, reportUnknownArgumentType]

	def transcribe(self, _samples: object, **options: str) -> tuple[list[SimpleNamespace], SimpleNamespace]:
		self.prompts.append(options["initial_prompt"])
		return [SimpleNamespace(text=self.said)], SimpleNamespace(language="fr")


def test_a_request_said_to_the_phone_is_corrected_with_the_pcs_glossary_and_keeps_what_whisper_heard(
	store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(correction.stream, "helper", lambda _prompt: [sys.executable, str(FAKE_CORRECTOR)])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	monkeypatch.setattr(ears_module, "decode", lambda _audio: np.zeros(0, np.float32))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	ears = Ears(corrector := Corrector())
	ears.model = whisper = Whisper("Demande à Cubernetis de relire la PR.")
	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	headers = {"Authorization": f"Bearer {phone}"}
	try:
		with TestClient(app, client=("127.0.0.1", 50000)) as client:
			assert client.post("/api/transcribe", headers=headers, content=b"audio").json()["text"] == whisper.said
			with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
				user.receive_json()
				appearance = {"name": "Claire", "skin": "", "face": "", "glossary": {"Kubernetes": ["Cubernetis"]}, "correct": True}
				on_pc.send_json({"kind": "appearance", **appearance})
				receive_until(user, "appearance")
				text = client.post("/api/transcribe", headers=headers, content=b"audio").json()["text"]
				assert (text, whisper.prompts[-1]) == ("Demande à Kubernetes de relire la PR.", "Kubernetes. Claire, question.")
				for said in (text, "Demande à Cubernetis de relire la PR."):
					user.send_json({"kind": "prompt", "conversation": "", "text": said})
					receive_until(on_pc, "prompt")
				shown = [receive_until(user, "event", "prompt") for _ in range(2)]
		assert [event.get("heard") for event in shown] == [whisper.said, None], "a typed prompt never shows a correction"
	finally:
		corrector.close()

