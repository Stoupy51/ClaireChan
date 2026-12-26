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
WORDS: dict[str, re.Pattern[str]] = {
	"fr": re.compile(
		r"\b(?:\w*[à-ÿœ]\w*|(?:[cdjlmnst]|qu)['\u2019](?=\w)|(?:je|tu|il|elle|nous|vous|ils|elles|le|la|les|un|une|du|des|de|et|est|sont|ce|cette"
		r"|ces|que|qui|quoi|dans|pour|pas|avec|sur|sous|mais|donc|ou|oui|non|mon|ma|mes|ton|ta|tes|sa|ses|leur|ont|fait|fais|dit|va|vais"
		r"|suis|peux|veux|faut|tout|tous|rien|bien|encore|alors|merci|bonjour|salut|au|aux|en)\b)", re.IGNORECASE,
	),
	"en": re.compile(
		r"\b(?:\w+['\u2019](?:s|t|m|re|ve|ll|d)|i|you|he|she|we|they|it|the|is|are|was|were|be|been|am|to|of|and|in|at|by|from|with|for|not"
		r"|that|this|these|those|there|here|what|which|who|how|why|when|my|your|his|her|its|our|their|do|does|did|have|has|had|will|would|can"
		r"|could|should|if|so|just|now|all|yes|hello|hi|bye|thanks|sure|done|let|go|up|out)\b", re.IGNORECASE,
	),
}
""" The words that tell each language, those both have, such as "on" or "plus", left out. """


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


# Functions
def language_of(text: str, otherwise: str) -> str:
	""" The language of `VOICES` a text is in, `otherwise` when its words do not tell.

	>>> language_of("C'est corrigé, relance the build.", "en"), language_of("It's in the résumé.", "fr"), language_of("Parfait.", "fr")
	('fr', 'en', 'fr')
	"""
	french, english = (len(WORDS[language].findall(text)) for language in ("fr", "en"))
	if french == english:
		return otherwise
	return "fr" if french > english else "en"

