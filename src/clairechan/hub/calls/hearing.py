""" What the microphone of a call tells: whether a voice is in it, whether the user is done, and whether the words are theirs. """
# Imports
import difflib
import re
from typing import Protocol

import numpy as np
import sherpa_onnx

from clairechan.hub.ears import RATE, VAD_MODEL, VAD_WINDOW, Samples

# Constants
PAUSE_S: float = 0.75
""" The silence that ends what the user says: a speaker who thinks pauses for 0.4 to 0.7 s within a request. """
HANGING_S: float = 1.6
""" The same after a word that calls for another. """
HANGING: re.Pattern[str] = re.compile(
	r"\b(?:à|aux?|avec|car|ces?|cette|dans|des?|donc|du|et|euh|l[ae]s?|leurs?|[mts](?:a|on|es)|mais|ne|nos|notre|ou|par|parce|pour"
	r"|puis|que|quel(?:le)?s?|sans|si|sur|une?|vers|vos|votre"
	r"|an?|and|as|because|but|into|my|or|our|the|their|to|uh|um|which|while|your)\W*$",
	re.IGNORECASE,
)
""" The words a sentence rarely ends on: Parakeet puts a full stop to whatever it hears, so that only the words tell. """
HUM: str = r"\W|\b(?:\w|ah|eh|euh|ha|heu|hein|h?m+h?m*|hu[hm]|oh|u[hm])\b"
""" One of the sounds that say nothing, a lone letter being what Parakeet writes of a noise. """
HUMS: re.Pattern[str] = re.compile(f"(?:{HUM})*", re.IGNORECASE)
""" What a listener says without taking the floor, silence included. """
NODS: re.Pattern[str] = re.compile(
	rf"(?:{HUM}|\b(?:d'accord|bien|ok(?:ay)?|ouais|oui|right|sure|voilà|yeah|yep|yes)\b)*", re.IGNORECASE,
)
""" What a listener also says to have her go on. """
NOD_S: float = 1.5
""" The seconds she still has to say under which a nod is an answer to her. """
LEVEL: float = 0.05
""" How loud the user is taken to be until they talk, as the root mean square of samples between -1 and 1. """
LEVEL_CHUNKS: int = 20
""" The sounds with a voice the user's level is averaged over. """
ENDED: float = 0.05
""" The share of that level under which the user is silent: the model still hears a voice up to 0.9 s after its end. """
FAINT: float = 0.35
""" The share of that level under which a voice heard over hers is her own, which the phone did not cancel whole. """
ECHO_SHARE: float = 0.7
""" The share of the words heard that must be hers, in her order, to be her own voice coming back through the microphone. """


# Classes
class Hears(Protocol):
	""" Follows the sound of one call, given in order: whether the user's voice is in it, `over_her` when she talks meanwhile. """

	def __call__(self, samples: Samples, *, over_her: bool) -> bool: ...


class Detector:
	""" Tells the user's voice from the noise around them, and from hers, which comes back fainter through their microphone. """

	def __init__(self) -> None:
		config = sherpa_onnx.VadModelConfig()
		config.silero_vad.model, config.sample_rate = str(VAD_MODEL), RATE
		config.silero_vad.min_speech_duration = config.silero_vad.min_silence_duration = 2 * VAD_WINDOW / RATE
		self.model = sherpa_onnx.VadModel.create(config)
		self.rest: Samples = np.zeros(0, np.float32)
		self.level = LEVEL
		""" How loud the user is while she says nothing. """

	def __call__(self, samples: Samples, *, over_her: bool) -> bool:
		sound: Samples = np.concatenate((self.rest, samples))
		whole = len(sound) - len(sound) % VAD_WINDOW
		self.rest = sound[whole:]
		# The model remembers the windows it was given, so none may be skipped once a voice is found
		if not sum(self.model.is_speech(sound[at:at + VAD_WINDOW]) for at in range(0, whole, VAD_WINDOW)):
			return False

		level = float(np.sqrt(np.mean(samples**2)))
		if level < (FAINT if over_her else ENDED) * self.level:
			return False
		if not over_her:
			self.level += (level - self.level) / LEVEL_CHUNKS
		return True


# Functions
def patience(text: str) -> float:
	""" The seconds of silence after which the user is taken to be done.

	>>> patience("Lance les tests."), patience("Lance les tests et.")
	(0.75, 1.6)
	"""
	return HANGING_S if HANGING.search(text) else PAUSE_S


def takes_the_floor(text: str, left_s: float) -> bool:
	""" Whether the user said something, rather than showed that they listen to her, who has `left_s` more seconds to say.

	>>> takes_the_floor("Attends.", 5), takes_the_floor("Mmh, hmm.", 0), takes_the_floor("", 0)
	(True, False, False)
	>>> takes_the_floor("Oui, d'accord.", 5), takes_the_floor("Oui, d'accord.", 0)
	(False, True)
	"""
	return not (NODS if left_s > NOD_S else HUMS).fullmatch(text)


def echoes(heard: str, said: str) -> bool:
	""" Whether the words heard are those she is saying.

	>>> echoes("les tests passent tous", "C'est bon, les tests passent tous."), echoes("attends, les tests", "Les tests passent.")
	(True, False)
	"""
	words, hers = (re.findall(r"\w+", text.lower()) for text in (heard, said))
	blocks = difflib.SequenceMatcher(None, words, hers, autojunk=False).get_matching_blocks()
	return sum(block.size for block in blocks) >= ECHO_SHARE * len(words)

