""" The voice of the calls: Piper on the hub's own CPU, a voice per language, so that no word leaves the machine. """
# Imports
import re
import threading
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import sherpa_onnx

from clairechan.hub import models
from clairechan.paths import APP_DATA

# Constants
VOICES: dict[str, str] = {"fr": "fr_FR-siwis-medium", "en": "en_US-kristin-medium"}
""" Siwis (CC-BY 4.0) and Kristin (public domain), 65 MB to download each. """
FOLDER: Path = APP_DATA / "voices"


# Classes
@dataclass(frozen=True)
class Sound:
	""" A line said: 16-bit mono samples, `rate` of them a second. """
	samples: bytes
	rate: int

	@property
	def lasts(self) -> float:
		return len(self.samples) / 2 / self.rate


class Mouth:
	""" Says one line at a time, each voice loaded at its first one. """

	def __init__(self) -> None:
		self.lock = threading.Lock()
		self.voices: dict[str, sherpa_onnx.OfflineTts] = {}

	def __call__(self, text: str, language: str) -> Sound:
		with self.lock:
			voice = self.voices.get(language) or self.load(language)
			said = voice.generate(re.sub(r"[*_`#]+", " ", text))
		return Sound((np.clip(said.samples, -1, 1) * 32767).astype(np.int16).tobytes(), said.sample_rate)

	def fetch(self) -> None:
		""" Downloads the voices that are missing, which the first call would wait for in silence. """
		with self.lock:
			for name in VOICES.values():
				models.fetched("tts-models", FOLDER / f"vits-piper-{name}")

	def load(self, language: str) -> sherpa_onnx.OfflineTts:
		name = VOICES[language]
		folder = models.fetched("tts-models", FOLDER / f"vits-piper-{name}")
		vits = sherpa_onnx.OfflineTtsVitsModelConfig(
			model=str(folder / f"{name}.onnx"), tokens=str(folder / "tokens.txt"), data_dir=str(folder / "espeak-ng-data"),
		)
		config = sherpa_onnx.OfflineTtsConfig(model=sherpa_onnx.OfflineTtsModelConfig(vits=vits, num_threads=4))
		self.voices[language] = voice = sherpa_onnx.OfflineTts(config)
		return voice

