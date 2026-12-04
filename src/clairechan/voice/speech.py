""" Her voice: each line she says translated into spoken Japanese by Claude Haiku, then said by AivisSpeech with its vowels timed.

The engine runs on the CPU, so that Whisper and games keep the GPU. It says a sentence in 3 s, and Haiku translates one in 1 to 2 s.
"""
# Imports
import bisect
import functools
import io
import itertools
import logging
import os
import queue
import re
import shutil
import subprocess
import threading
import time
import urllib.request
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import numpy as np
import py7zr
import sounddevice as sd
import soundfile as sf
import stouputils as stp
from numpy.typing import NDArray
from PySide6.QtCore import QObject, Signal
from stouputils.typing import JsonDict

from clairechan.parts import part
from clairechan.voice.japanese import API, Engine, Translator, spoken

# Constants
type Vowels = tuple[tuple[float, str], ...]
""" The vowels of a spoken line, each with the second of its sound it starts at, and an empty one where the line ends. """
LOG: logging.Logger = logging.getLogger("clairechan")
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
SENTENCE: re.Pattern[str] = re.compile(r"[^。\uff01\uff1f!?\s][^。\uff01\uff1f!?]*[。\uff01\uff1f!?]*")
""" A sentence of a Japanese line, ended by 。 or a full-width or plain ! or ?, synthesized on its own to be said sooner. """
RATE: int = 24000
""" Samples per second of the sound, played in one stream per line, its sentences following without reopening the device. """
ENGINE_API: Engine = Engine(API)
""" The engine her voice uses, started by the app when nothing answers there. """
QUIET_SHARE: float = 0.1
""" Loudness a silence counts for, as a share of the average one, so a pause still lasts a moment. """

CHUNK_S: float = 0.05
""" Sound written at a time, so that `Voice.hush` cuts a line within that much. """
FADE_S: float = 0.2
""" How long a hushed line takes to fade out. """


# Classes
@stp.inheritable
class Voice(QObject):
	""" Says her lines one at a time, each translated on a thread of its own while the one before it is said on another. """
	started = Signal(object)
	""" The `Vowels` of the line her voice starts saying. """

	def __init__(self, style: int | None, volume: float, wait_for_user: Callable[[], None] = lambda: None) -> None:
		""" Readies the engine with the voice of `style` and the translator, or leaves them to her first line when None.

		`wait_for_user` returns once the user is not talking to her: a line ready before then waits for it.
		"""
		super().__init__()
		self.volume = volume
		""" From 0 to 1, read at each piece of sound so that a line being said follows the slider. """
		self.wait_for_user = wait_for_user
		self.lines: queue.Queue[tuple[str, int]] = queue.Queue()
		self.translated_lines: queue.Queue[tuple[str, int, int]] = queue.Queue()
		""" Lines in Japanese with their style and the `hushes` they came after, waiting for the line being said. """
		self.hushes = 0
		""" How many times she was hushed: a line from before the last time is dropped, translated or being said. """
		self.engine: subprocess.Popen[bytes] | None = None
		self.translator = part("translator", Translator)()
		""" Translates a line said before in the same words again, whose sentences `synthesize` then keeps. """
		self.on = style is not None
		""" Whether her voice is on, as `switch` last left it. """
		self.starting = threading.Lock()
		""" Held while the engine starts, so that two threads never start two. """
		threading.Thread(target=self.translate_lines, args=(style,), daemon=True).start()
		threading.Thread(target=self.say_lines, daemon=True).start()

	def say(self, text: str, style: int) -> None:
		""" Says the text in the engine's style, once the line before it is said. A line still waiting is dropped for it.

		Nothing is said while her voice is off.
		"""
		if self.on:
			self.lines.put((text, style))

	def hush(self) -> None:
		""" Stops the line being said and drops those waiting. """
		for waiting in (self.lines, self.translated_lines):
			with waiting.mutex:
				waiting.queue.clear()
		self.hushes += 1

	def close(self) -> None:
		if self.engine:
			self.engine.kill()
		self.translator.close()

	def switch(self, *, on: bool, style: int) -> None:
		""" Off, hushes her and stops the engine and the translator, which her next line starts again once she is on.
		On again, readies the engine with the voice of `style` on a thread, so that her next line does not wait for it. """
		if on == self.on:
			return
		self.on = on
		if on:
			threading.Thread(target=self.ready_engine, args=(style,), daemon=True).start()
			return
		self.hush()
		self.stop_processes()

	def stop_processes(self) -> None:
		self.close()
		self.engine = None

	def ready_engine(self, style: int) -> None:
		try:
			self.ensure_engine()
			if self.on:
				ENGINE_API.initialize(style)
		except Exception:
			LOG.exception("Could not ready her voice")

	def ensure_engine(self) -> None:
		""" Starts the engine unless one answers, and stops it again if she was switched off while it started. """
		with self.starting:
			if not self.engine and not ENGINE_API.answers():
				self.engine = start_engine()
			if not self.on and self.engine:
				self.engine.kill()
				self.engine = None

	def translate_lines(self, style: int | None) -> None:
		if style is not None:
			self.ready_engine(style)
			self.translator.start()
			# Switched off while they started
			if not self.on:
				self.stop_processes()
		while True:
			text, style = self.lines.get()
			if not self.lines.empty():
				LOG.info("Not said, a newer line replaced it: %s", text)
				continue

			hushes = self.hushes
			try:
				japanese = spoken(text, self.translator)
			except Exception:
				LOG.exception("Could not translate: %s", text)
				continue
			if not japanese:
				LOG.warning("Not said, left untranslated: %s", text)
			elif hushes != self.hushes:
				LOG.info("Not said, hushed while translated: %s", japanese)
			else:
				self.translated_lines.put((japanese, style, hushes))

	def say_lines(self) -> None:
		while True:
			japanese, style, hushes = self.translated_lines.get()
			self.wait_for_user()
			if not self.translated_lines.empty() or hushes != self.hushes:
				LOG.info("Not said, hushed or replaced by a newer line: %s", japanese)
				continue
			LOG.info("Said: %s", japanese)
			try:
				self.speak(japanese, style, hushes)
			except Exception:
				LOG.exception("Could not say: %s", japanese)

	def speak(self, japanese: str, style: int, hushes: int) -> None:
		""" Says each sentence once it is synthesized, the next one being synthesized while it plays. """
		self.ensure_engine()
		if self.hushes != hushes:
			return
		chunk = round(CHUNK_S * RATE)
		with (
			ThreadPoolExecutor(max_workers=1) as synthesizer,
			sd.OutputStream(samplerate=RATE, channels=1, dtype="float32") as stream,
		):
			for sentence in [synthesizer.submit(synthesize, text, style) for text in SENTENCE.findall(japanese)]:
				timing, wav = sentence.result()
				sound, _rate = sf.read(io.BytesIO(wav), dtype="float32")
				self.started.emit(timing)
				for start in range(0, len(sound), chunk):
					if self.hushes != hushes:
						fade = sound[start:start + round(FADE_S * RATE)]
						stream.write(fade * np.linspace(1, 0, len(fade), dtype=np.float32) * np.float32(self.volume))
						synthesizer.shutdown(cancel_futures=True)
						return
					stream.write(sound[start:start + chunk] * np.float32(self.volume))


# Functions
def vowels(query: JsonDict, sound: NDArray[np.float32]) -> Vowels:
	""" When each vowel of an `audio_query` starts in a `sound` of the engine's rate, the pause after a phrase being one too.

	The engine does not tell how long each sound lasts, so the vowels share the sound between its silences by loudness.
	Each takes the same amount of sound, so a quiet stretch passes quickly.

	>>> query = {"prePhonemeLength": 0.1, "postPhonemeLength": 0.1, "accent_phrases": [
	... 	{"moras": [{"vowel": "a"}, {"vowel": "N"}], "pause_mora": {"vowel": "pau"}},
	... ]}
	>>> vowels(query, np.ones(RATE))
	((0.1, 'a'), (0.367, 'N'), (0.633, 'pau'), (0.9, ''))
	>>> vowels(query, np.concatenate([np.ones(RATE // 2), np.zeros(RATE // 2)]))
	((0.1, 'a'), (0.24, 'N'), (0.379, 'pau'), (0.9, ''))
	"""
	moras = [
		mora for phrase in query["accent_phrases"]
		for mora in [*phrase["moras"], *([phrase["pause_mora"]] if phrase["pause_mora"] else [])]
	]
	start, end = query["prePhonemeLength"], len(sound) / RATE - query["postPhonemeLength"]
	spoken = np.abs(sound[round(start * RATE):round(end * RATE)])
	floor = float(spoken.mean()) * QUIET_SHARE
	reached = list(itertools.accumulate(float(loudness) + floor for loudness in spoken))
	starts = (start + bisect.bisect_left(reached, reached[-1] * i / len(moras)) / RATE for i in range(len(moras)))
	return (*((round(at, 3), mora["vowel"]) for at, mora in zip(starts, moras, strict=True)), (round(end, 3), ""))


@functools.lru_cache(maxsize=64)
def synthesize(japanese: str, style: int) -> tuple[Vowels, bytes]:
	""" The vowels and the WAV sound of the text said in the engine's style, kept for the sentences she says again. """
	query = ENGINE_API.query(japanese, style, RATE)
	wav = ENGINE_API.synthesis(query, style)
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
	while not ENGINE_API.answers() and time.monotonic() < deadline:
		time.sleep(0.5)
	return engine


def install_engine() -> None:
	""" Downloads the engine (0.2 GB) and unpacks it into `ENGINE`, then her voice (0.25 GB) into `MODEL`. """
	package = ENGINE.with_suffix(".7z")
	for url, path in ((ENGINE_URL, package), (MODEL_URL, MODEL)):
		path.parent.mkdir(parents=True, exist_ok=True)
		with urllib.request.urlopen(url) as response, path.open("wb") as file:
			shutil.copyfileobj(response, file)
	with py7zr.SevenZipFile(package) as archive:
		archive.extractall(ENGINE)
	package.unlink()

