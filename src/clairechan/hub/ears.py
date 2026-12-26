""" The hub's ears: what a phone's microphone hears, written as it is said by NVIDIA's Parakeet on the server's CPU.

A client of `DICTATE_URL` sends its sound as 16-bit mono samples at `RATE`, then any text once it is done,
and is told a `Heard` each time the words change, the last one `final`. The PC's Whisper writes that last one while the PC is on:
Parakeet guesses the language as it goes, at times turning French into English halfway.
"""
# Imports
import asyncio
import logging
import threading
import urllib.request
from collections.abc import Awaitable, Callable, Mapping, Sequence
from pathlib import Path
from typing import Protocol

import msgspec
import numpy as np
import sherpa_onnx
from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from starlette.requests import HTTPConnection

from clairechan.hub import models, security
from clairechan.hub.store import Device
from clairechan.paths import APP_DATA
from clairechan.voice.correction import Corrector

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
type Samples = np.ndarray[tuple[int], np.dtype[np.float32]]
DICTATE_URL: str = "/ws/dictate"
MODEL: Path = APP_DATA / "dictation" / "sherpa-onnx-nemo-parakeet-tdt-0.6b-v3-int8"
""" Parakeet TDT 0.6b v3 (CC-BY-4.0, 490 MB to download): 25 European languages, punctuated, 5 s of speech in under a second. """
VAD_URL: str = "https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/silero_vad.onnx"
""" Silero VAD (MIT, 0.6 MB), which tells whether a stretch of sound holds a voice. """
VAD_MODEL: Path = APP_DATA / "dictation" / "silero_vad.onnx"
VAD_WINDOW: int = 512
NAMES: tuple[str, ...] = ("Claude", "Claude Opus", "Claude Sonnet", "Claude Haiku", "Claude Fable")
""" What Parakeet mishears unless told to expect it, as it is told her name and the PC's glossary. """
NAME_BOOST: float = 1.5
""" How much likelier an expected word becomes: from 3 on, it starts replacing words that sound like it. """
RATE: int = 16_000
BYTES_S: int = 2 * RATE
""" Bytes of a second of the sound a client sends. """
SETTLE_BYTES: int = 12 * BYTES_S
""" The longest sound transcribed again as it grows: a longer one is settled into text up to its quietest moment. """
PAUSED_BYTES: int = 3 * BYTES_S
""" The sound written as well alone as with what follows a pause. """
FRESH_BYTES: int = BYTES_S // 4
""" The new sound worth transcribing again. """
SKIPPED_WORDS: int = 3
""" Words a hearing may lack of those already told before it is held back: Parakeet now and then skips a sentence. """
HELD_HEARINGS: int = 10
""" Hearings in a row held back at most, after which the shorter text is taken for what was said. """
LONGEST_BYTES: int = 600 * BYTES_S
MAX_TERMS: int = 200
""" Glossary terms the hub keeps, and mistakes of each, cut to `MAX_TERM` letters. """
MAX_TERM: int = 80


# Classes
class Heard(msgspec.Struct, frozen=True):
	text: str
	""" Everything said since the dictation began. """
	final: bool


class Transcriber(Protocol):
	def __call__(self, samples: Samples) -> str:
		""" The words of a stretch of sound, empty when nothing is said. """
		...

	def correct(self, text: str) -> str:
		""" The text of a finished dictation, with what was misheard put right. """
		...


class Ears:
	""" Parakeet, loaded once, with one transcription at a time. """

	def __init__(self, corrector: Corrector | None = None) -> None:
		""" Corrects what Parakeet misheard with `corrector` once the PC sends a glossary and asks for it. """
		self.lock = threading.Lock()
		self.model: sherpa_onnx.OfflineRecognizer | None = None
		self.detector: sherpa_onnx.VoiceActivityDetector | None = None
		self.name = "Claire"
		self.glossary: dict[str, tuple[str, ...]] = {}
		self.corrector = corrector
		self.corrects = False

	def __call__(self, samples: Samples) -> str:
		# Sherpa reads "/" as the end of a word to expect, and " :" as its boost
		expected = "/".join(term.replace("/", " ").replace(":", " ") for term in (self.name, *NAMES, *self.glossary))
		with self.lock:
			model = self.loaded()
			if not self.speaks(samples):
				return ""
			stream = model.create_stream(hotwords=expected)
			stream.accept_waveform(RATE, samples)
			model.decode_stream(stream)
			return stream.result.text.strip()

	def speaks(self, samples: Samples) -> bool:
		""" Whether a voice is in the sound: Parakeet writes words of its own on a click or a breath. """
		assert self.detector
		self.detector.reset()
		for start in range(0, len(samples), VAD_WINDOW):
			self.detector.accept_waveform(samples[start:start + VAD_WINDOW])
			if self.detector.is_speech_detected():
				return True
		# A word said as the sound ends is a segment only once flushed
		self.detector.flush()
		return not self.detector.empty()

	def load(self) -> None:
		""" Downloads and loads the models now, so that the first dictation does not wait for them. """
		with self.lock:
			self.loaded()

	def loaded(self) -> sherpa_onnx.OfflineRecognizer:
		if self.model:
			return self.model
		models.fetched("asr-models", MODEL)
		if not VAD_MODEL.exists():
			partial = VAD_MODEL.with_suffix(".part")
			urllib.request.urlretrieve(VAD_URL, partial)
			partial.rename(VAD_MODEL)

		config = sherpa_onnx.VadModelConfig()
		# Under its default of 0.5, so that a quiet voice is kept
		config.silero_vad.model, config.silero_vad.threshold, config.sample_rate = str(VAD_MODEL), 0.3, RATE
		self.detector = sherpa_onnx.VoiceActivityDetector(config, buffer_size_in_seconds=SETTLE_BYTES // BYTES_S + 1)

		# To expect words, sherpa wants a SentencePiece vocabulary with scores: the earlier a token, the likelier
		tokens = (MODEL / "tokens.txt").read_text(encoding="utf-8").splitlines()
		vocabulary = MODEL / "bpe.vocab"
		vocabulary.write_text("".join(f"{line.rsplit(' ', 1)[0]}\t{-rank}\n" for rank, line in enumerate(tokens)), encoding="utf-8")

		self.model = sherpa_onnx.OfflineRecognizer.from_transducer(
			encoder=str(MODEL / "encoder.int8.onnx"), decoder=str(MODEL / "decoder.int8.onnx"),
			joiner=str(MODEL / "joiner.int8.onnx"), tokens=str(MODEL / "tokens.txt"), model_type="nemo_transducer",
			num_threads=4, decoding_method="modified_beam_search", hotwords_score=NAME_BOOST,
			modeling_unit="bpe", bpe_vocab=str(vocabulary),
		)
		return self.model

	def rename(self, name: str) -> None:
		""" Has Parakeet expect her name, `name`, as the PC told the hub. """
		self.name = name

	def learn(self, glossary: Mapping[str, Sequence[str]], *, correct: bool) -> None:
		""" Takes the glossary the PC sent, its terms each with the ways Whisper misheard it, and whether Haiku corrects with it. """
		self.glossary = {
			str(term)[:MAX_TERM]: tuple(str(heard)[:MAX_TERM] for heard in mistakes[:MAX_TERMS])
			for term, mistakes in list(glossary.items())[:MAX_TERMS]
		}
		self.corrects = correct and bool(self.glossary)
		if self.corrects and self.corrector and not self.corrector.process:
			self.corrector.start()

	def correct(self, text: str) -> str:
		return self.corrector(text, self.glossary) if self.corrects and self.corrector else text

	def heard_as(self, request: str) -> str:
		""" What the ears wrote of one of the last requests Haiku corrected, empty for any other request. """
		return self.corrector.heard_as(request) if self.corrector else ""


class Words:
	""" What one client says: the text already settled, and the sound still transcribed again as it grows. """

	def __init__(self, ears: Transcriber) -> None:
		self.ears = ears
		self.sound = bytearray()
		self.settled: list[str] = []
		self.rest, self.written = "", 0
		""" The last text of the sound that is not settled, and how much of that sound it holds. """

	async def text(self) -> str:
		while len(self.sound) > SETTLE_BYTES:
			cut = 2 * quietest(samples_of(self.sound[:SETTLE_BYTES]))
			self.settled.append(await asyncio.to_thread(self.ears, samples_of(self.sound[:cut])))
			del self.sound[:cut]
		self.written = len(self.sound)
		self.rest = await asyncio.to_thread(self.ears, samples_of(self.sound)) if self.sound else ""
		return " ".join(filter(None, (*self.settled, self.rest)))

	def paused(self) -> None:
		""" Settles the last text, whose sound ends on a silence, once it is long enough to be slow to write again. """
		if self.written > PAUSED_BYTES:
			self.settled.append(self.rest)
			del self.sound[:self.written]
			self.rest, self.written = "", 0


class Dictation(Words):
	""" What one client dictates. Both its coroutines run on the hub's loop, which alone touches it. """

	def __init__(self, ears: Transcriber, rewrite: Callable[[bytes], Awaitable[str]]) -> None:
		""" `rewrite` writes the whole sound of a finished dictation better than `ears`, or gives nothing. """
		super().__init__(ears)
		self.rewrite = rewrite
		self.whole = bytearray()
		self.fresh = 0
		self.ended = False
		self.news = asyncio.Event()

	async def listen(self, socket: WebSocket) -> None:
		""" Takes the sound until the client says it is done.

		Raises:
			WebSocketDisconnect: It went away, or sent more than `LONGEST_BYTES`.
		"""
		received = 0
		while not self.ended:
			message = await socket.receive()
			if message["type"] == "websocket.disconnect" or received > LONGEST_BYTES:
				raise WebSocketDisconnect
			chunk: bytes = message.get("bytes") or b""
			self.ended = not chunk
			self.sound += chunk
			self.whole += chunk
			self.fresh += len(chunk)
			received += len(chunk)
			self.news.set()

	async def write(self, socket: WebSocket) -> None:
		""" Tells the client the words as they change, the last time once it is done. """
		told, short = "", 0
		while True:
			await self.news.wait()
			self.news.clear()
			ended = self.ended
			if not ended and self.fresh < FRESH_BYTES:
				continue
			self.fresh = 0
			text = await self.text()
			skips = len(told.split()) - len(text.split()) > SKIPPED_WORDS

			if ended:
				text = await self.finished(told if skips else text)
				await socket.send_text(msgspec.json.encode(Heard(text=text, final=True)).decode())
				return
			short = short + 1 if skips else 0
			if text != told and not 0 < short <= HELD_HEARINGS:
				told = text
				await socket.send_text(msgspec.json.encode(Heard(text=text, final=False)).decode())

	async def finished(self, heard: str) -> str:
		""" The whole dictation written once more, `heard` being the best of its hearings. """
		# Only for what `ears` found words in: Whisper writes some of its own on silence
		if not heard:
			return ""
		return await asyncio.to_thread(self.ears.correct, await self.rewrite(bytes(self.whole)) or heard)


# Functions
def samples_of(sound: bytearray | bytes) -> Samples:
	""" A copy of 16-bit sound in floats from -1 to 1. """
	return np.frombuffer(sound, np.int16).astype(np.float32) / 32768.0


def quietest(samples: Samples) -> int:
	""" Where to cut the sound: the middle of its quietest 0.3 s after its first third, most likely between two sentences.

	>>> loud = np.ones(12 * RATE, np.float32)
	>>> loud[7 * RATE:8 * RATE] = 0
	>>> 7 <= quietest(loud) / RATE <= 8
	True
	"""
	start, window = len(samples) // 3, 3 * RATE // 10
	energy = np.cumsum(np.square(samples[start:], dtype=np.float64))
	return start + int(np.argmin(energy[window:] - energy[:-window])) + window // 2


def add_ears(
	app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], ears: Transcriber,
	rewrite: Callable[[bytes], Awaitable[str]],
) -> None:
	""" Transcribes what a client says as it says it, on a thread, so that the hub goes on relaying the conversations meanwhile.
	`rewrite` is given each finished dictation, as `Dictation` says. """

	@app.websocket(DICTATE_URL)
	async def dictate(socket: WebSocket) -> None:
		# Accepted before being refused, so that a browser reads why
		await socket.accept()
		if not authorize(socket, "client"):
			await socket.close(security.UNAUTHORIZED)
			return

		dictation = Dictation(ears, rewrite)
		writing = asyncio.create_task(dictation.write(socket))
		try:
			await dictation.listen(socket)
			await writing
			await socket.close()
		except WebSocketDisconnect:
			pass
		finally:
			writing.cancel()

