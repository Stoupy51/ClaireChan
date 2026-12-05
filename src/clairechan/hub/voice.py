""" The hub's voice: her replies said in Japanese for the phones that want them, translated by Haiku and synthesized by
an AivisSpeech Engine on the server's CPU, as her PC says them. """
# Imports
import logging
import threading
from collections.abc import Callable

from clairechan.voice.japanese import Engine, spoken

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.hub")
RATE: int = 24000
""" Samples per second of the sound sent: enough for a voice, half the size of the engine's own rate. """
SYNTHESIS_S: float = 120.0
""" The longest a synthesis may take on a busy CPU before the phone gets its own voice instead. """


# Classes
class HubVoice:
	""" Says a reply in Japanese as a WAV sound, one at a time, so that the server's CPU is not shared between two lines. """

	def __init__(self, engine: Engine, style: int, translate: Callable[[str], str]) -> None:
		""" Speaks in the engine's `style`, its first one when 0, the lines `translate` puts in Japanese. """
		self.engine, self.style, self.translate = engine, style, translate
		self.lock = threading.Lock()

	def rename(self, name: str) -> None:
		""" Has the translator translate the lines of the character called `name`, as the PC told the hub. """
		if callable(rename := getattr(self.translate, "rename", None)):
			rename(name)

	def __call__(self, text: str) -> bytes | None:
		""" The sound of the reply, None when the engine does not answer or nothing of the line is left to say. """
		with self.lock:
			if not self.engine.answers():
				LOG.info("No voice: the engine does not answer at %s", self.engine.api)
				return None
			japanese = spoken(text, self.translate)
			if not japanese:
				LOG.info("No voice: left untranslated: %s", text[:80])
				return None
			if not self.style:
				self.style = self.engine.first_style()
			return self.engine.synthesis(self.engine.query(japanese, self.style, RATE), self.style, SYNTHESIS_S)

