""" What a voice engine does for her voice: get ready, and turn a sentence into sound with the vowels her mouth follows. """
# Imports
import bisect
import itertools
from dataclasses import dataclass

import numpy as np
import stouputils as stp
from numpy.typing import NDArray

# Constants
type Vowels = tuple[tuple[float, str], ...]
""" The vowels of a spoken line, each with the second of its sound it starts at, and an empty one where the line ends. """
MOUTH_STEP_S: float = 0.12
""" Length of the stretch of sound one mouth shape lasts, when her mouth follows the loudness of a sound without vowels. """
QUIET_SHARE: float = 0.1
""" Loudness a silence counts for, as a share of the average one, so a pause still lasts a moment. """


# Classes
@dataclass(frozen=True)
class Spoken:
	""" A sentence said: its sound, mono between -1 and 1, its rate, and its vowels, empty when the engine does not tell them. """
	sound: NDArray[np.float32]
	rate: int
	vowels: Vowels = ()

	def timed(self) -> Vowels:
		""" Its vowels, else shapes that follow the loudness of its sound. """
		return self.vowels or loudness_vowels(self.sound, self.rate)


@stp.inheritable
class Synthesizer:
	""" A voice engine, by the name the config's `voice_engine` gives it.
	A package adds one through an entry point of `clairechan.voices` that names a subclass.
	"""
	japanese: bool = True
	""" Whether it says Japanese, so that her lines are translated first when `voice_language` is "ja". """

	@stp.abstract
	def ready(self, style: int) -> None:
		""" Starts the engine unless it runs, and loads the voice of `style`, which a first line would otherwise wait for.

		Raises:
			OSError: The engine cannot be reached or started.
		"""
		raise NotImplementedError

	@stp.abstract
	def synthesize(self, text: str, style: int) -> Spoken:
		""" The sentence said in the voice of `style`. """
		raise NotImplementedError

	@stp.overridable
	def stop(self) -> None:
		""" Stops what `ready` started, which a later `ready` starts again. """


# Functions
def loudness_vowels(sound: NDArray[np.float32], rate: int) -> Vowels:
	""" Mouth shapes that follow the loudness of a sound: wide where it is loud, round where it is softer, closed where it is quiet.

	>>> loudness_vowels(np.concatenate([np.ones(100), np.full(100, 0.5), np.zeros(100)]).astype(np.float32), 1000)
	((0.0, 'a'), (0.12, 'o'), (0.24, 'N'), (0.3, ''))
	"""
	step = max(1, round(MOUTH_STEP_S * rate))
	levels = [float(np.abs(sound[start:start + step]).mean()) for start in range(0, len(sound), step)]
	average = sum(levels) / len(levels) if levels else 0.0
	shapes = ["a" if level >= average else "o" if level >= 0.3 * average else "N" for level in levels]
	changes = [(round(index * step / rate, 3), shape) for index, shape in enumerate(shapes) if not index or shapes[index - 1] != shape]
	return (*changes, (round(len(sound) / rate, 3), ""))


def shared_vowels(moras: list[str], sound: NDArray[np.float32], rate: int, start: float, end: float) -> Vowels:
	""" When each of `moras` starts in `sound`, said between `start` and `end` seconds,
	sharing the sound between its silences by loudness: each takes the same amount of sound, so a quiet stretch passes quickly.

	>>> shared_vowels(["a", "N", "pau"], np.ones(1000, np.float32), 1000, 0.1, 0.9)
	((0.1, 'a'), (0.366, 'N'), (0.633, 'pau'), (0.9, ''))
	"""
	spoken = np.abs(sound[round(start * rate):round(end * rate)])
	floor = float(spoken.mean()) * QUIET_SHARE
	reached = list(itertools.accumulate(float(loudness) + floor for loudness in spoken))
	starts = (start + bisect.bisect_left(reached, reached[-1] * i / len(moras)) / rate for i in range(len(moras)))
	return (*((round(at, 3), mora) for at, mora in zip(starts, moras, strict=True)), (round(end, 3), ""))

