""" The hub's ears: who may dictate, the words told as the sound comes, and the glossary that corrects them. """
# Imports
import asyncio
import base64
import sys
from pathlib import Path
from types import SimpleNamespace

import msgspec
import numpy as np
import pytest
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner, send
from starlette.websockets import WebSocketDisconnect
from stouputils.typing import JsonDict

from clairechan.hub.ears import DICTATE_URL, FRESH_BYTES, RATE, Dictation, Ears, Heard, Samples, Transcriber
from clairechan.hub.security import UNAUTHORIZED
from clairechan.hub.server import create_app
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_runner
from clairechan.voice import correction
from clairechan.voice.correction import Corrector

# Constants
FAKE_CORRECTOR: Path = Path(__file__).with_name("fake_corrector.py")


# Classes
class TimingEars:
	""" Hears how long each stretch of sound lasts, and puts a full stop to a finished dictation. """

	def __call__(self, samples: Samples) -> str:
		return f"{len(samples) / RATE:.1f}s"

	def correct(self, text: str) -> str:
		return f"{text}."


class RecitingEars(TimingEars):
	""" Hears one line after the other, whatever the sound. """

	def __init__(self, lines: list[str]) -> None:
		self.lines, self.heard = lines, 0

	def __call__(self, samples: Samples) -> str:
		self.heard += 1
		return self.lines[self.heard - 1]


class Parakeet:
	""" Stands in for sherpa's recogniser, hearing the request it is given and keeping the words it is told to expect. """

	def __init__(self, said: str) -> None:
		self.said, self.expected = said, list[str]()

	def create_stream(self, *, hotwords: str) -> SimpleNamespace:
		self.expected.append(hotwords)
		return SimpleNamespace(accept_waveform=lambda _rate, _samples: None, result=SimpleNamespace(text=self.said))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]

	def decode_stream(self, stream: SimpleNamespace) -> None:
		pass


# Functions
async def no_pc(_sound: bytes) -> str:
	return ""


def hearing(store: Store, ears: Transcriber, tmp_path: Path) -> TestClient:
	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	return TestClient(app, client=("127.0.0.1", 50000))


def dictate(client: TestClient, token: str, sound: bytes) -> JsonDict:
	""" Says the sound to the hub's ears, then that it is done, and gives the final words. """
	with client.websocket_connect(f"{DICTATE_URL}?token={token}") as socket:
		socket.send_bytes(sound)
		socket.send_text("end")
		while not (heard := socket.receive_json())["final"]:
			pass
	return heard


def test_only_a_paired_client_may_dictate(store: Store, client: TestClient) -> None:
	for token in ("", "stolen", store.pair("pc", "runner")):
		with client.websocket_connect(f"{DICTATE_URL}?token={token}") as socket, pytest.raises(WebSocketDisconnect) as refused:
			socket.receive_json()
		assert refused.value.code == UNAUTHORIZED


def test_the_words_are_told_as_the_sound_comes_then_corrected_once_it_ends(store: Store, tmp_path: Path) -> None:
	phone = store.pair("phone", "client")
	with hearing(store, TimingEars(), tmp_path) as client, client.websocket_connect(f"{DICTATE_URL}?token={phone}") as socket:
		socket.send_bytes(bytes(RATE))
		while_speaking = socket.receive_json()
		socket.send_bytes(bytes(RATE))
		socket.send_text("end")
		while not (final := socket.receive_json())["final"]:
			pass

	assert while_speaking == {"text": "0.5s", "final": False}
	assert final == {"text": "1.0s.", "final": True}


@pytest.mark.parametrize(("last", "written"), [
	("Ouvre la page. Puis relance, merci", "Ouvre la page. Puis relance, merci."),
	("Ouvre la page.", "Ouvre la page. Puis relance le serveur.."),
])
def test_a_hearing_that_skips_words_already_told_does_not_take_them_away(last: str, written: str) -> None:
	""" Parakeet now and then leaves a sentence out of one hearing of a sound that grows, the last one included. """
	hearings = ["Ouvre la page.", "Ouvre la page. Puis relance le serveur.", "Ouvre la page.", last]
	ears = RecitingEars(hearings)
	told: list[str] = []

	async def send_text(data: str) -> None:
		told.append(msgspec.json.decode(data, type=Heard).text)

	async def say() -> None:
		dictation = Dictation(ears, no_pc)
		writing = asyncio.create_task(dictation.write(SimpleNamespace(send_text=send_text)))  # pyright: ignore[reportArgumentType]
		for heard in range(1, len(hearings)):
			dictation.sound += bytes(FRESH_BYTES)
			dictation.fresh += FRESH_BYTES
			dictation.news.set()
			while ears.heard < heard:
				await asyncio.sleep(0)
		dictation.ended = True
		dictation.news.set()
		await writing

	asyncio.run(say())
	assert told == [hearings[0], hearings[1], written]


def test_the_pc_writes_a_finished_dictation_while_it_is_connected(store: Store, tmp_path: Path) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	url = f"{DICTATE_URL}?token={phone}"
	with hearing(store, TimingEars(), tmp_path) as client, runner(client, pc) as on_pc, client.websocket_connect(url) as socket:
		socket.send_bytes(bytes(2 * RATE))
		socket.send_text("end")
		asked = receive_until(on_pc, "transcribe")
		send(on_pc, to_runner.Transcribed(request=str(asked["request"]), text="Deux armes dual wield"))
		while not (heard := socket.receive_json())["final"]:
			pass

	assert len(base64.b64decode(str(asked["sound"]))) == 2 * RATE
	# The hub still corrects what the PC wrote
	assert heard["text"] == "Deux armes dual wield."


def test_a_long_dictation_is_settled_up_to_a_quiet_moment(store: Store, tmp_path: Path) -> None:
	sound = np.full(14 * RATE, 3000, np.int16)
	sound[7 * RATE:8 * RATE] = 0
	with hearing(store, TimingEars(), tmp_path) as client:
		heard = dictate(client, store.pair("phone", "client"), sound.tobytes())

	settled, rest = (float(part.strip("s.")) for part in str(heard["text"]).split())
	assert 7 <= settled <= 8
	assert settled + rest == pytest.approx(14, abs=0.1)  # pyright: ignore[reportUnknownMemberType]


def test_a_request_said_to_the_phone_is_corrected_with_the_pcs_glossary_and_keeps_what_was_heard(
	store: Store, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(correction.stream, "helper", lambda _prompt: [sys.executable, str(FAKE_CORRECTOR)])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	ears = Ears(corrector := Corrector())
	ears.model = parakeet = Parakeet("Demande à Cubernetis de relire la PR.")  # pyright: ignore[reportAttributeAccessIssue]
	monkeypatch.setattr(ears, "speaks", lambda _samples: True)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	try:
		with hearing(store, ears, tmp_path) as client:
			assert dictate(client, phone, bytes(RATE))["text"] == parakeet.said
			with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
				user.receive_json()
				appearance = {"name": "Ana", "skin": "", "face": "", "glossary": {"Kubernetes": ["Cubernetis"]}, "correct": True}
				on_pc.send_json({"kind": "appearance", **appearance})
				receive_until(user, "appearance")
				text = dictate(client, phone, bytes(RATE))["text"]
				expected = parakeet.expected[-1].split("/")
				assert (text, expected[0], expected[-1]) == ("Demande à Kubernetes de relire la PR.", "Ana", "Kubernetes")
				for said in (text, "Demande à Cubernetis de relire la PR."):
					user.send_json({"kind": "prompt", "conversation": "", "text": said})
					receive_until(on_pc, "prompt")
				shown = [receive_until(user, "event", "prompt") for _ in range(2)]
		assert [event.get("heard") for event in shown] == [parakeet.said, None], "a typed prompt never shows a correction"
	finally:
		corrector.close()

