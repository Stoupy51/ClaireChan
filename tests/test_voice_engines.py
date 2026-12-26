""" Her voice engines: picked by name, a package's among them, what each says of a line, and the mouth without vowels. """
# Imports
import io
import urllib.error
import wave
from pathlib import Path
from types import SimpleNamespace
from typing import override

import numpy as np
import pytest

from clairechan import modules
from clairechan.voice import engines
from clairechan.voice.engines import Spoken, Synthesizer, aivisspeech, windows
from clairechan.voice.engines.aivisspeech import AivisSpeech, Voicevox
from clairechan.voice.engines.windows import WindowsVoice
from clairechan.voice.speech import Voice


# Classes
class Parrot(Synthesizer):
	""" A package's engine, which says nothing. """
	japanese: bool = False

	@override
	def ready(self, style: int) -> None:
		return None

	@override
	def synthesize(self, text: str, style: int) -> Spoken:
		return Spoken(np.zeros(10, np.float32), 10)


# Functions
@pytest.fixture
def packages(monkeypatch: pytest.MonkeyPatch) -> dict[str, object]:
	""" The engines packages add, by entry point name, empty until the test adds one. """
	found: dict[str, object] = {}

	def entry_points(*, group: str) -> list[SimpleNamespace]:
		if group != engines.ENTRY_GROUP:
			return []
		return [
			SimpleNamespace(name=name, value=f"{name}:Engine", load=lambda loaded=loaded: loaded) for name, loaded in found.items()
		]

	monkeypatch.setattr(modules, "entry_points", entry_points)
	modules.told()
	return found


def test_an_engine_is_picked_by_name_and_an_unknown_one_leaves_her_aivisspeech(packages: dict[str, object]) -> None:
	assert type(engines.engine("")) is AivisSpeech
	assert type(engines.engine("voicevox")) is Voicevox
	assert type(engines.engine("sapi")) is WindowsVoice
	assert modules.told() == []
	assert type(engines.engine("piper")) is AivisSpeech
	assert modules.told() == ["There is no voice engine piper, so she speaks with aivisspeech"]


def test_a_package_adds_an_engine_and_a_broken_one_is_told(packages: dict[str, object]) -> None:
	packages["parrot"] = Parrot
	packages["broken"] = print
	assert engines.names() == ["aivisspeech", "voicevox", "windows", "sapi", "broken", "parrot"]
	assert type(engines.engine("parrot")) is Parrot
	assert type(engines.engine("broken")) is AivisSpeech
	assert modules.told() == ["The voice engine broken (broken:Engine) is not a Synthesizer"]


def test_voicevox_not_running_is_told_rather_than_started(monkeypatch: pytest.MonkeyPatch) -> None:
	def refused(_self: object, _path: str, timeout: float = 1) -> bytes:
		raise urllib.error.URLError("refused")

	monkeypatch.setattr(aivisspeech.Engine, "get", refused)
	with pytest.raises(OSError, match="start the VOICEVOX app"):
		Voicevox().ready(1)


def test_an_engine_that_ended_is_started_again_with_her_voice_for_her_next_line(monkeypatch: pytest.MonkeyPatch) -> None:
	class Process:
		def __init__(self) -> None:
			self.ended: int | None = None

		def poll(self) -> int | None:
			return self.ended

		def kill(self) -> None:
			self.ended = 1

	def refused(_self: object, _path: str, timeout: float = 1) -> bytes:
		raise urllib.error.URLError("refused")

	started: list[Process] = []
	loaded: list[str] = []

	def start_engine() -> Process:
		started.append(Process())
		return started[-1]

	def post(_self: object, path: str) -> bytes:
		loaded.append(path)
		return b""

	monkeypatch.setattr(aivisspeech.Engine, "get", refused)
	monkeypatch.setattr(aivisspeech.Engine, "post", post)
	monkeypatch.setattr(aivisspeech, "start_engine", start_engine)
	voice = AivisSpeech()
	voice.ready(1)
	voice.ready(1)
	assert (len(started), len(loaded)) == (1, 1)
	started[0].kill()
	voice.ready(1)
	assert (len(started), len(loaded)) == (2, 2)


def test_her_voice_is_installed_only_once_its_download_is_whole(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	model = tmp_path / "voices" / "mai.aivmx"
	cut = io.BytesIO(b"half")

	def urlopen(url: str) -> io.BytesIO:
		if url == aivisspeech.ENGINE_URL:
			return io.BytesIO(b"engine")
		return cut

	def copyfileobj(source: io.BytesIO, target: io.BufferedWriter) -> None:
		target.write(source.read())
		if source is cut:
			raise ConnectionResetError("cut")

	monkeypatch.setattr(aivisspeech, "ENGINE", tmp_path / "engine")
	monkeypatch.setattr(aivisspeech, "MODEL", model)
	monkeypatch.setattr(aivisspeech.urllib.request, "urlopen", urlopen)
	monkeypatch.setattr(aivisspeech.shutil, "copyfileobj", copyfileobj)
	with pytest.raises(ConnectionResetError):
		aivisspeech.install_engine()
	assert (tmp_path / "engine.7z").read_bytes() == b"engine"
	assert not model.exists()


def test_the_windows_voice_says_a_line_and_her_mouth_follows_its_loudness(monkeypatch: pytest.MonkeyPatch) -> None:
	said: list[bytes] = []

	def run(command: list[str], *, input: bytes, env: dict[str, str], **_options: object) -> None:
		said.append(input)
		with wave.open(env["CLAIRECHAN_WAV"], "wb") as file:
			file.setnchannels(1)
			file.setsampwidth(2)
			file.setframerate(16000)
			file.writeframes(np.concatenate([np.full(1600, 16000), np.zeros(1600)]).astype(np.int16).tobytes())

	monkeypatch.setattr(windows.subprocess, "run", run)
	spoken = WindowsVoice().synthesize("Bonjour !", 1)
	assert said == [b"Bonjour !"]
	assert (spoken.rate, len(spoken.sound), spoken.vowels) == (16000, 3200, ())
	assert spoken.timed()[0] == (0.0, "a")
	assert spoken.timed()[-1] == (0.2, "")
	assert "N" in dict(spoken.timed()).values()


def test_what_she_says_of_a_line_follows_the_engine_and_the_language() -> None:
	voice = Voice(None, 1.0, engine="windows", language="same")
	assert voice.to_say("Done: ```rm -r build``` it is clean.") == "Done:  it is clean."
	assert not voice.translates
	voice.set_engine("aivisspeech", "same", 1)
	assert (voice.to_say("Hello."), voice.to_say("こんにちは。")) == ("", "こんにちは。")
	assert not voice.translates
	voice.set_engine("aivisspeech", "ja", 1)
	assert voice.translates


def test_a_new_engine_stops_the_one_before(monkeypatch: pytest.MonkeyPatch) -> None:
	stopped: list[str] = []
	def stop(engine: AivisSpeech) -> None:
		stopped.append(type(engine).__name__)

	monkeypatch.setattr(AivisSpeech, "stop", stop)
	voice = Voice(None, 1.0)
	voice.set_engine("windows", "same", 1)
	assert stopped == ["AivisSpeech"]
	assert isinstance(voice.synthesizer, WindowsVoice)
	voice.set_engine("windows", "same", 1)
	assert stopped == ["AivisSpeech"]

