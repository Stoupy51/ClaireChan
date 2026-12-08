""" Her Japanese voice: the translator and the engine her PC says her lines with, and the hub saying them for the phones. """
# Imports
import io
import json
import sys
import urllib.error
import urllib.parse
import wave
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from clairechan.claude_code import stream
from clairechan.hub.server import create_app
from clairechan.hub.store import Store
from clairechan.hub.voice import HubVoice
from clairechan.voice import japanese
from clairechan.voice.engines import aivisspeech
from clairechan.voice.japanese import TRANSLATOR_PROMPT, Engine, Translator

# Constants
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_claude.py")
STYLE: int = 888753760


# Classes
class FakeEngine(Engine):
	""" AivisSpeech Engine's answers, without the engine: each request is kept, the sound is a second of a tone. """

	def __init__(self, *, running: bool = True) -> None:
		super().__init__("http://engine.test:10101")
		self.running = running
		self.requests: list[tuple[str, bytes]] = []

	def get(self, path: str, timeout: float = 1) -> bytes:
		if not self.running:
			raise urllib.error.URLError("refused")
		self.requests.append((path, b""))
		if path == "/speakers":
			return json.dumps([{"name": "まい", "styles": [{"name": "ノーマル", "id": STYLE}]}]).encode()
		return b'"1.3.0"'

	def post(self, path: str, body: bytes = b"", timeout: float | None = None) -> bytes:
		self.requests.append((path, body))
		if path.startswith("/audio_query"):
			query = {"prePhonemeLength": 0.1, "postPhonemeLength": 0.1, "accent_phrases": [
				{"moras": [{"vowel": "o"}, {"vowel": "a"}], "pause_mora": None},
			]}
			return json.dumps(query).encode()
		if path.startswith("/synthesis"):
			rate = json.loads(body)["outputSamplingRate"]
			return wav(np.sin(np.linspace(0, 440 * 2 * np.pi, rate)) * 0.5, rate)
		return b""


# Functions
def wav(samples: np.ndarray[tuple[int], np.dtype[np.float64]], rate: int) -> bytes:
	sound = io.BytesIO()
	with wave.open(sound, "wb") as file:
		file.setnchannels(1)
		file.setsampwidth(2)
		file.setframerate(rate)
		file.writeframes((samples * 32767).astype(np.int16).tobytes())
	return sound.getvalue()


def rate_of(sound: bytes) -> int:
	with wave.open(io.BytesIO(sound)) as file:
		return file.getframerate()


def test_the_translator_is_started_and_spoken_to_as_before(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	assert stream.helper(TRANSLATOR_PROMPT) == [
		"claude", "-p", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--model", "haiku",
		"--effort", "low", "--no-session-persistence", "--tools", "", "--setting-sources", "", "--system-prompt", TRANSLATOR_PROMPT,
	]
	seen = tmp_path / "seen.jsonl"
	monkeypatch.setattr(japanese.stream, "helper", lambda _prompt: [sys.executable, str(FAKE_CLAUDE), str(seen)])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	translator = Translator(env=None)
	try:
		assert translator("こんにちは") == "Done: <line>こんにちは</line>"
		assert translator("こんにちは") == "Done: <line>こんにちは</line>"
	finally:
		translator.close()
	sent = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
	assert sent == [{"type": "user", "message": {"role": "user", "content": "<line>こんにちは</line>"}}]


def test_an_answer_without_kana_is_asked_once_more_of_a_fresh_conversation(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	seen = tmp_path / "seen.jsonl"
	starts: list[str] = []

	def helper(prompt: str) -> list[str]:
		starts.append(prompt)
		return [sys.executable, str(FAKE_CLAUDE), str(seen)]

	monkeypatch.setattr(japanese.stream, "helper", helper)
	translator = Translator(env=None)
	try:
		translator.start()
		assert translator("Bonjour") == "Done: <line>Bonjour</line>"
	finally:
		translator.close()
	assert len(starts) == 2
	assert len(seen.read_text(encoding="utf-8").splitlines()) == 2
	assert "without kana, asked again in a fresh conversation: Done: <line>Bonjour</line>" in caplog.text


def test_japanese_quotation_marks_are_not_said() -> None:
	assert japanese.spoken("Bonjour", lambda _text: "「こんにちは」") == "こんにちは"
	assert japanese.spoken("「ありがとう」『はい』", lambda _text: "unused") == "ありがとうはい"


def test_the_pc_synthesizes_a_sentence_at_its_own_rate_with_its_vowels(monkeypatch: pytest.MonkeyPatch) -> None:
	engine = FakeEngine()
	monkeypatch.setattr(aivisspeech, "ENGINE_API", engine)
	aivisspeech.synthesize.cache_clear()
	spoken = aivisspeech.AivisSpeech().synthesize("おはよう。", 7)
	assert [vowel for _at, vowel in spoken.vowels] == ["o", "a", ""]
	assert spoken.rate == aivisspeech.RATE
	assert len(spoken.sound) == aivisspeech.RATE
	paths = [path for path, _body in engine.requests]
	assert paths == [f"/audio_query?{urllib.parse.urlencode({'text': 'おはよう。', 'speaker': 7})}", "/synthesis?speaker=7"]


@pytest.fixture
def store(tmp_path: Path) -> Store:
	return Store(tmp_path / "hub.db")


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
	assert rate_of(said.content) == 24000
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

