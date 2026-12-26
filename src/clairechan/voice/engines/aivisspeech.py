""" AivisSpeech Engine, her default voice: Japanese, on the CPU, installed by the app with her voice, Mai, on first use.
VOICEVOX Engine speaks the same API on its own port, which the user starts from the VOICEVOX app.
"""
# Imports
import functools
import io
import os
import shutil
import subprocess
import time
import urllib.request
from pathlib import Path
from typing import override

import numpy as np
import py7zr
import soundfile as sf
import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.voice.engines.base import Spoken, Synthesizer, Vowels, shared_vowels
from clairechan.voice.japanese import API, Engine

# Constants
ENGINE_URL: str = "https://github.com/Aivis-Project/AivisSpeech-Engine/releases/download/1.2.0/AivisSpeech-Engine-Windows-x64-1.2.0.7z.001"
ENGINE: Path = Path(os.environ["LOCALAPPDATA"]) / "ClaireChan" / "aivisspeech"
""" The engine unpacked (0.8 GB), kept out of the roaming `APP_DATA`. """
RUN: Path = ENGINE / "Windows-x64" / "run.exe"
MODEL_ID: str = "e9339137-2ae3-4d41-9394-fb757a7e61e6"
""" Her voice on AivisHub: Mai, by MAHOPROGRAM, under the ACML 1.0 license, found at hub.aivis-project.com/aivm-models/. """
MODEL_URL: str = f"https://api.aivis-project.com/v1/aivm-models/{MODEL_ID}/download?model_type=AIVMX"
MODEL: Path = Path(os.environ["APPDATA"]) / "AivisSpeech-Engine" / "Models" / f"{MODEL_ID}.aivmx"
""" Where the engine looks for the voices it offers. """
STARTUP_S: float = 180.0
""" The first start loads the speech models, which takes longer than the next ones. """
RATE: int = 24000
""" Samples per second of the sound it makes. """
ENGINE_API: Engine = Engine(API)
""" The engine her voice uses, started by the app when nothing answers there. """
VOICEVOX_API: str = "http://127.0.0.1:50021"
""" VOICEVOX Engine's usual port, where the VOICEVOX app runs it. """


# Classes
@stp.inheritable
class AivisSpeech(Synthesizer):
	""" AivisSpeech Engine at `API`: one already running, such as the AivisSpeech app's, is used as it is,
	else the app starts its own.
	"""

	def __init__(self) -> None:
		self.process: subprocess.Popen[bytes] | None = None
		self.readied: set[int] = set()
		""" The styles whose voice the engine loaded since it started. """

	@property
	def api(self) -> Engine:
		return ENGINE_API

	@override
	def ready(self, style: int) -> None:
		self.start()
		if style not in self.readied:
			self.api.initialize(style)
			self.readied.add(style)

	def start(self) -> None:
		""" Starts the engine unless one answers, again when the one started before has ended. """
		if self.process and self.process.poll() is not None:
			self.stop()
		if not self.process and not self.api.answers():
			self.process = start_engine()

	@override
	def synthesize(self, text: str, style: int) -> Spoken:
		vowels, wav = synthesize(self.api, text, style)
		return Spoken(sf.read(io.BytesIO(wav), dtype="float32")[0], RATE, vowels)

	@override
	def stop(self) -> None:
		if self.process:
			self.process.kill()
		self.process = None
		self.readied.clear()


@stp.inheritable
class Voicevox(AivisSpeech):
	""" VOICEVOX Engine at `VOICEVOX_API`, which the VOICEVOX app starts: the app never installs or starts it. """

	def __init__(self) -> None:
		super().__init__()
		self.engine = Engine(VOICEVOX_API)

	@property
	@override
	def api(self) -> Engine:
		return self.engine

	@override
	def start(self) -> None:
		if not self.api.answers():
			raise OSError(f"VOICEVOX does not answer at {VOICEVOX_API}: start the VOICEVOX app")


# Functions
def vowels(query: JsonDict, sound: np.ndarray[tuple[int], np.dtype[np.float32]]) -> Vowels:
	""" When each vowel of an `audio_query` starts in a `sound` at `RATE`, the pause after a phrase being one too.

	The engine does not tell how long each sound lasts, so the vowels share the sound between its silences by loudness.

	>>> query = {"prePhonemeLength": 0.1, "postPhonemeLength": 0.1, "accent_phrases": [
	... 	{"moras": [{"vowel": "a"}, {"vowel": "N"}], "pause_mora": {"vowel": "pau"}},
	... ]}
	>>> vowels(query, np.ones(RATE, np.float32))
	((0.1, 'a'), (0.367, 'N'), (0.633, 'pau'), (0.9, ''))
	>>> vowels(query, np.concatenate([np.ones(RATE // 2), np.zeros(RATE // 2)]).astype(np.float32))
	((0.1, 'a'), (0.24, 'N'), (0.379, 'pau'), (0.9, ''))
	"""
	moras: list[str] = [
		mora["vowel"] for phrase in query["accent_phrases"]
		for mora in [*phrase["moras"], *([phrase["pause_mora"]] if phrase["pause_mora"] else [])]
	]
	return shared_vowels(moras, sound, RATE, query["prePhonemeLength"], len(sound) / RATE - query["postPhonemeLength"])


@functools.lru_cache(maxsize=64)
def synthesize(api: Engine, japanese: str, style: int) -> tuple[Vowels, bytes]:
	""" The vowels and the WAV sound of the text said in the engine's style, kept for the sentences she says again. """
	query = api.query(japanese, style, RATE)
	wav = api.synthesis(query, style)
	return vowels(query, sf.read(io.BytesIO(wav), dtype="float32")[0]), wav


def start_engine() -> subprocess.Popen[bytes]:
	""" The engine, installed first if needed, once it answers. """
	if not (RUN.exists() and MODEL.exists()):
		install_engine()
	engine = subprocess.Popen(
		[str(RUN), "--port", API.rsplit(":", 1)[-1]],
		stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
	)
	deadline = time.monotonic() + STARTUP_S
	while engine.poll() is None and not ENGINE_API.answers() and time.monotonic() < deadline:
		time.sleep(0.5)
	return engine


def install_engine() -> None:
	""" Downloads the engine (0.2 GB) and unpacks it into `ENGINE`, then her voice (0.25 GB) into `MODEL`. """
	package = ENGINE.with_suffix(".7z")
	for url, path in ((ENGINE_URL, package), (MODEL_URL, MODEL)):
		path.parent.mkdir(parents=True, exist_ok=True)
		# Under its name once whole: a download cut short would pass for her voice at the next start
		part = path.with_name(f"{path.name}.part")
		with urllib.request.urlopen(url) as response, part.open("wb") as file:
			shutil.copyfileobj(response, file)
		part.replace(path)
	with py7zr.SevenZipFile(package) as archive:
		archive.extractall(ENGINE)
	package.unlink()

