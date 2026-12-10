""" The hub's ears: how a recording is decoded, who may have one transcribed and the glossary that corrects it. """
# Imports
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
from fastapi.testclient import TestClient
from hub_clients import receive_until, runner

from clairechan.hub import ears as ears_module
from clairechan.hub.ears import Ears, decode
from clairechan.hub.server import create_app
from clairechan.hub.store import Store
from clairechan.voice import correction
from clairechan.voice.correction import Corrector

# Constants
FAKE_CORRECTOR: Path = Path(__file__).with_name("fake_corrector.py")


# Functions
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

