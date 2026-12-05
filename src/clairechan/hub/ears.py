""" The hub's ears: what a phone recorded while its push to talk was held, transcribed by Whisper on the server's CPU. """
# Imports
import io
import threading
from typing import Any

import numpy as np

# Constants
MODEL: str = "small"
""" Whisper's model on a CPU without AVX-512: a few seconds for a request, `large-v3-turbo` would take ten times longer. """
SPELLING: str = "Claire, question."
""" Given to Whisper as the text before, so that it writes her name as it is spelled. """
RATE: int = 16_000
""" The sample rate Whisper hears at. """


# Classes
class Ears:
	""" Whisper, loaded on the first recording, then kept, with one transcription at a time. """

	def __init__(self) -> None:
		self.lock = threading.Lock()
		self.model: Any = None
		self.spelling = SPELLING

	def rename(self, name: str) -> None:
		""" Has Whisper spell her name `name`, as the PC told the hub. """
		self.spelling = f"{name}, question."

	def __call__(self, audio: bytes) -> tuple[str, str]:
		""" The text and the language of a recording, in any format FFmpeg reads (Opus in WebM from a phone). """
		samples = decode(audio)
		with self.lock:
			if self.model is None:
				from faster_whisper import WhisperModel

				self.model = WhisperModel(MODEL, device="cpu", compute_type="int8")
			segments, info = self.model.transcribe(
				samples, beam_size=1, vad_filter=True, condition_on_previous_text=False, initial_prompt=self.spelling,
			)
			text = " ".join(segment.text.strip() for segment in segments).strip()
			return ("" if text.casefold().removeprefix("hey ") == self.spelling.casefold() else text), info.language


# Functions
def decode(audio: bytes) -> np.ndarray[tuple[int], np.dtype[np.float32]]:
	""" A recording as Whisper hears it: mono, at `RATE`, in floats from -1 to 1. Decoded here, as faster-whisper's own decoding
	passes PyAV an option its version 19 no longer takes. """
	import av

	resampler = av.AudioResampler(format="s16", layout="mono", rate=RATE)
	chunks: list[np.ndarray[Any, Any]] = []
	with av.open(io.BytesIO(audio), mode="r") as container:
		for frame in container.decode(audio=0):
			chunks.extend(resampled.to_ndarray().reshape(-1) for resampled in resampler.resample(frame))
		chunks.extend(resampled.to_ndarray().reshape(-1) for resampled in resampler.resample(None))
	return (np.concatenate(chunks) if chunks else np.zeros(0, np.int16)).astype(np.float32) / 32768.0

