""" AivisSpeech Engine's answers without the engine, which the tests of her voice and of the hub's share. """
# Imports
import io
import json
import urllib.error
import wave

import numpy as np

from clairechan.voice.japanese import Engine

# Constants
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

