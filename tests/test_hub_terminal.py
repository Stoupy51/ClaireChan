""" The sessions of a terminal and the past ones: what the hub shows of them and how it goes on with them. """
# Imports

from claude_hooks import payload
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner
from stouputils.typing import JsonDict

from clairechan.hub.store import Store


# Functions
def test_a_conversation_spoken_to_the_pc_shows_on_the_hub_and_goes_on_from_the_phone(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({"kind": "adopt", "conversation": "voice-1", "title": "Le projet"})
		assert receive_until(user, "conversation")["title"] == "Le projet"
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "event": {"kind": "prompt", "text": "Lance les tests."}})
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "event": {"kind": "reply", "text": "Ils passent."}})
		assert receive_until(user, "event", "reply")["text"] == "Ils passent."
		report = {"kind": "prompt", "text": "Lis son rapport.", "origin": "child"}
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "event": report})
		assert receive_until(user, "event", "prompt")["origin"] == "child"
		on_pc.send_json({"kind": "event", "conversation": "voice-1", "event": {"kind": "reply", "text": "Résumé."}})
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
		report = {"kind": "prompt", "text": "Lis son rapport.", "origin": "child"}
		on_pc.send_json({"kind": "event", "conversation": "voice-2", "event": report})
		assert receive_until(user, "conversation")["title"] == ""
		on_pc.send_json({"kind": "event", "conversation": "voice-2", "event": {"kind": "prompt", "text": "Range le Bureau."}})
		assert receive_until(user, "conversation")["title"] == "Range le Bureau"


def test_a_terminal_session_shows_live_and_goes_on_from_the_phone_in_its_folder(store: Store, client: TestClient) -> None:
	terminal, phone, pc = store.pair("pc-terminal", "terminal"), store.pair("phone", "client"), store.pair("pc", "runner")
	headers = {"Authorization": f"Bearer {terminal}"}
	hook = payload("UserPromptSubmit", session_id="s9", cwd="D:\\dev\\site", prompt="Corrige le menu.")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		assert client.post("/api/hook", json=hook, headers=headers).status_code == 204
		assert receive_until(user, "event", "prompt")["text"] == "Corrige le menu."
		client.post("/api/hook", json={**hook, "hook_event_name": "Stop", "last_assistant_message": "Corrigé."}, headers=headers)
		assert receive_until(user, "event", "reply")["text"] == "Corrigé."

		user.send_json({"kind": "prompt", "conversation": "s9", "text": "Et le pied de page ?"})
		continued = receive_until(on_pc, "prompt")
		assert (continued["session"], continued["cwd"]) == ("s9", "D:\\dev\\site")
	assert client.post("/api/hook", json=hook).status_code == 401


def test_a_terminal_session_stopped_on_the_phone_is_told_to_stop_by_its_next_hook(store: Store, client: TestClient) -> None:
	terminal, phone = store.pair("pc-terminal", "terminal"), store.pair("phone", "client")
	headers = {"Authorization": f"Bearer {terminal}"}
	hook = payload("UserPromptSubmit", session_id="s9", cwd="C:/projects/site", prompt="Range tout.")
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


def test_an_import_whose_sessions_have_the_wrong_shape_is_refused_naming_the_field(store: Store, client: TestClient) -> None:
	headers = {"Authorization": f"Bearer {store.pair('pc-terminal', 'terminal')}"}
	body: JsonDict = {"conversations": [{"id": "old1", "events": [{"kind": "prompt", "text": 3}]}]}
	refused = client.post("/api/import", json=body, headers=headers)
	assert refused.status_code == 400
	assert "$.conversations[0].events[0].text" in refused.json()["error"]
	assert store.conversation("old1") is None


def test_past_sessions_are_imported_once_with_their_history(store: Store, client: TestClient) -> None:
	terminal = store.pair("pc-terminal", "terminal")
	said: list[JsonDict] = [{"kind": "prompt", "text": "Refais le menu."}, {"kind": "reply", "text": "Refait."}]
	entry: JsonDict = {"id": "old1", "title": "Le site", "runner": "wsl", "session": "", "cwd": "", "updated": 100.0, "events": said}
	headers = {"Authorization": f"Bearer {terminal}"}
	assert client.post("/api/import", json={"conversations": [entry]}, headers=headers).json() == {"added": 1}
	assert client.post("/api/import", json={"conversations": [entry]}, headers=headers).json() == {"added": 0}
	assert "User: Refais le menu.\nClaire: Refait." in store.handoff("old1", pictures=False)[0]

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

