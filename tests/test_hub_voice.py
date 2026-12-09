""" The hub saying a reply in Japanese for the phones that listen. """
# Imports
import io
import wave
from collections.abc import Iterator
from pathlib import Path

import pytest
from fake_engine import STYLE, FakeEngine
from fastapi.testclient import TestClient

from clairechan.hub.server import create_app
from clairechan.hub.store import Store
from clairechan.hub.voice import HubVoice


# Functions
@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
	store = Store(tmp_path / "hub.db")
	yield store
	store.db.close()


def hub(store: Store, tmp_path: Path, speaker: HubVoice | None) -> TestClient:
	app = create_app(store, ["127.0.0.0/8"], lambda _audio: ("", ""), machines=tmp_path / "machines.toml", speaker=speaker)
	return TestClient(app, client=("127.0.0.1", 50000))


def reply_on_server(client: TestClient, store: Store, text: str, *, listening: bool) -> tuple[str, int, str]:
	""" The conversation, the reply's number and the phone's token, once the server's runner replied `text` to the phone. """
	phone, server = store.pair("phone", "client"), store.pair("server", "runner")
	with client.websocket_connect(f"/ws/client?token={phone}") as user, \
		client.websocket_connect("/ws/runner", headers={"Authorization": f"Bearer {server}"}) as runner:
		user.receive_json()
		user.send_json({"kind": "prompt", "conversation": "", "text": "Quel temps fait-il ?"})
		while (message := runner.receive_json())["kind"] != "prompt":
			pass
		conversation = message["conversation"]
		if listening:
			user.send_json({"kind": "speak", "conversation": conversation})
		runner.send_json({"kind": "event", "conversation": conversation, "type": "reply", "text": text})
		while (event := user.receive_json()).get("type") != "reply":
			pass
	return conversation, event["id"], phone


@pytest.fixture
def translated() -> list[str]:
	return []


@pytest.fixture
def engine() -> FakeEngine:
	return FakeEngine()


@pytest.fixture
def client(store: Store, tmp_path: Path, engine: FakeEngine, translated: list[str]) -> Iterator[TestClient]:
	def translate(text: str) -> str:
		translated.append(text)
		return "いい天気だよ。"

	with hub(store, tmp_path, HubVoice(engine, 0, translate)) as test_client:
		yield test_client


def test_a_reply_on_the_server_is_said_in_japanese_to_the_phone_that_listens(
	store: Store, client: TestClient, engine: FakeEngine, translated: list[str],
) -> None:
	phone = store.pair("other", "client")
	with client.websocket_connect(f"/ws/client?token={phone}") as user:
		assert user.receive_json()["speech"] is True

	conversation, number, phone = reply_on_server(client, store, "Il fait beau : ```print(1)``` voilà.", listening=True)
	url = f"/api/conversations/{conversation}/events/{number}/voice"
	said = client.get(url, headers={"Authorization": f"Bearer {phone}"})
	assert said.status_code == 200
	assert said.headers["content-type"] == "audio/wav"
	with wave.open(io.BytesIO(said.content)) as file:
		assert file.getframerate() == 24000
	assert translated == ["Il fait beau :  voilà."]
	synthesized = [path for path, _body in engine.requests if path.startswith("/synthesis")]
	assert synthesized == [f"/synthesis?speaker={STYLE}"]

	# Asked again, the sound is the one already made
	assert client.get(url, headers={"Authorization": f"Bearer {phone}"}).content == said.content
	assert len(translated) == 1
	assert client.get(url).status_code == 401
	prompt = f"/api/conversations/{conversation}/events/{number - 1}/voice"
	assert client.get(prompt, headers={"Authorization": f"Bearer {phone}"}).status_code == 404
	elsewhere = f"/api/conversations/other/events/{number}/voice"
	assert client.get(elsewhere, headers={"Authorization": f"Bearer {phone}"}).status_code == 404


def test_a_reply_nobody_listens_to_is_said_only_when_a_phone_asks(
	store: Store, client: TestClient, translated: list[str],
) -> None:
	conversation, number, phone = reply_on_server(client, store, "C'est fait.", listening=False)
	assert translated == []
	said = client.get(f"/api/conversations/{conversation}/events/{number}/voice", headers={"Authorization": f"Bearer {phone}"})
	assert said.status_code == 200
	assert translated == ["C'est fait."]


def test_without_an_engine_that_answers_the_phone_uses_its_own_voice(
	store: Store, client: TestClient, engine: FakeEngine, translated: list[str],
) -> None:
	engine.running = False
	conversation, number, phone = reply_on_server(client, store, "C'est fait.", listening=True)
	said = client.get(f"/api/conversations/{conversation}/events/{number}/voice", headers={"Authorization": f"Bearer {phone}"})
	assert said.status_code == 503
	assert translated == []


def test_a_hub_without_a_voice_says_so_to_the_phone(store: Store, tmp_path: Path) -> None:
	with hub(store, tmp_path, None) as client:
		conversation, number, phone = reply_on_server(client, store, "C'est fait.", listening=True)
		with client.websocket_connect(f"/ws/client?token={phone}") as user:
			assert user.receive_json()["speech"] is False
		said = client.get(f"/api/conversations/{conversation}/events/{number}/voice", headers={"Authorization": f"Bearer {phone}"})
		assert said.status_code == 404

