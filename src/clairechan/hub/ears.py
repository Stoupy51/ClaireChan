""" The hub's ears: what a phone recorded while its push to talk was held, transcribed by Whisper on the server's CPU. """
# Imports
import asyncio
import io
import threading
from collections.abc import Callable, Mapping, Sequence
from typing import Any

import numpy as np
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub import security
from clairechan.hub.store import Device
from clairechan.voice.correction import Corrector, whisper_prompt

# Constants
MODEL: str = "small"
""" Whisper's model on a CPU without AVX-512: a few seconds for a request, `large-v3-turbo` would take ten times longer. """
SPELLING: str = "Claire, question."
""" Given to Whisper as the text before, so that it writes her name as it is spelled. """
RATE: int = 16_000
""" The sample rate Whisper hears at. """
MAX_TERMS: int = 200
""" Glossary terms the hub keeps, and mistakes of each, cut to `MAX_TERM` letters. """
MAX_TERM: int = 80
type Transcriber = Callable[[bytes], tuple[str, str]]
""" The text and the language of a recording. """
RECORDING_BYTES: int = 10_000_000
""" The largest recording transcribed, about ten minutes of Opus. """


# Classes
class Ears:
	""" Whisper, loaded on the first recording, then kept, with one transcription at a time. """

	def __init__(self, corrector: Corrector | None = None) -> None:
		""" Corrects what Whisper misheard with `corrector` once the PC sends a glossary and asks for it. """
		self.lock = threading.Lock()
		self.model: Any = None
		self.spelling = SPELLING
		self.glossary: dict[str, tuple[str, ...]] = {}
		self.corrector = corrector
		self.correct = False

	def rename(self, name: str) -> None:
		""" Has Whisper spell her name `name`, as the PC told the hub. """
		self.spelling = f"{name}, question."

	def learn(self, glossary: Mapping[str, Sequence[str]], *, correct: bool) -> None:
		""" Takes the glossary the PC sent, its terms each with the ways Whisper misheard it, and whether Haiku corrects with it. """
		self.glossary = {
			str(term)[:MAX_TERM]: tuple(str(heard)[:MAX_TERM] for heard in mistakes[:MAX_TERMS])
			for term, mistakes in list(glossary.items())[:MAX_TERMS]
		}
		self.correct = correct and bool(self.glossary)
		if self.correct and self.corrector and not self.corrector.process:
			self.corrector.start()

	def heard_as(self, request: str) -> str:
		""" What Whisper wrote of one of the last requests Haiku corrected, empty for any other request. """
		return self.corrector.heard_as(request) if self.corrector else ""

	def __call__(self, audio: bytes) -> tuple[str, str]:
		""" The text and the language of a recording, in any format FFmpeg reads (Opus in WebM from a phone). """
		samples = decode(audio)
		with self.lock:
			if self.model is None:
				from faster_whisper import WhisperModel

				self.model = WhisperModel(MODEL, device="cpu", compute_type="int8")
			tokenizer = self.model.hf_tokenizer
			prompt = whisper_prompt(self.spelling, tuple(self.glossary), lambda text: len(tokenizer.encode(text).ids))
			segments, info = self.model.transcribe(
				samples, beam_size=1, vad_filter=True, condition_on_previous_text=False, initial_prompt=prompt,
			)
			text = " ".join(segment.text.strip() for segment in segments).strip()
		if not text or text.casefold().removeprefix("hey ") in (self.spelling.casefold(), prompt.casefold()):
			return "", info.language
		return (self.corrector(text, self.glossary) if self.correct and self.corrector else text), info.language


# Functions
def decode(audio: bytes) -> np.ndarray[tuple[int], np.dtype[np.float32]]:
	""" A recording as Whisper hears it: mono, at `RATE`, in floats from -1 to 1. Decoded here, as faster-whisper's own decoding
	passes PyAV an option its version 19 rejects. """
	import av

	resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
	chunks: list[np.ndarray[Any, Any]] = []
	with av.open(io.BytesIO(audio), mode="r") as container:
		for frame in container.decode(audio=0):
			chunks.extend(resampled.to_ndarray().reshape(-1) for resampled in resampler.resample(frame))
		chunks.extend(resampled.to_ndarray().reshape(-1) for resampled in resampler.resample(None))
	return (np.concatenate(chunks) if chunks else np.zeros(0, np.int16)).astype(np.float32) / 32768.0


def add_ears(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], ears: Transcriber) -> None:
	""" Transcribes what a client recorded, on a thread, so that the hub goes on relaying the conversations meanwhile. """

	@app.post("/api/transcribe")
	async def transcribe(request: Request) -> JSONResponse:
		if not authorize(request, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		audio = await security.body_of(request, RECORDING_BYTES)
		if not audio:
			return JSONResponse({"error": "empty or too long"}, status_code=413)
		text, language = await asyncio.to_thread(ears, audio)
		return JSONResponse({"text": text, "language": language})

