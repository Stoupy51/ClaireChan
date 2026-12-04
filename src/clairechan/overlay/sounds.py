""" Her chimes: the sounds of a data folder `sounds/<id>/`, as its `sounds.toml` gives them.

.. code-block:: toml

	format = 1
	name = "Bells"
	author = "Stoupy51"
	license = "MIT"                 # required, shown in the menu
	wake = [880.0, 1318.5]          # a list of notes in Hz, rung as a bell arpeggio,
	done = "done.wav"               # or a WAV file of the folder, 8, 16 or 32 bits

`wake` rings as she starts listening, `done` as a reply or a task ends.
A pack that lacks one of them, or whose WAV does not read, is skipped, her face tells why, and she keeps the default pack.
"""
# Imports
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import cast

import numpy as np

from clairechan import modules

# Constants
DEFAULT: str = "bells"
""" The pack ClaireChan ships, and the one she rings when the pack asked for is missing or broken. """
CUES: tuple[str, ...] = ("wake", "done")
""" When she rings: as she starts listening, and as a reply or a task ends. """
RATE: int = 44100
""" Sample rate of the arpeggios rung from notes. """
SAMPLE_TYPES: dict[int, type[np.integer]] = {1: np.uint8, 2: np.int16, 4: np.int32}
""" The NumPy type of a WAV's samples, by their width in bytes. """

type Samples = np.ndarray[tuple[int, ...], np.dtype[np.float32]]


# Classes
@dataclass(frozen=True)
class Sound:
	""" A chime ready to play: its samples between -1 and 1, one column per channel, and their rate. """
	samples: Samples
	rate: int


@dataclass(frozen=True)
class Pack:
	""" A pack of chimes that reads: who made it under what license, and its sound for each of `CUES`. """
	id: str
	path: Path
	name: str
	author: str
	license: str
	sounds: dict[str, Sound]


# Functions
def bell(*notes: float) -> Samples:
	""" A short bell arpeggio of the given frequencies in Hz, sampled at `RATE`.

	>>> bell(880.0, 1318.5).shape
	(21168,)
	"""
	t = np.arange(int(0.4 * RATE)) / RATE
	step = int(0.08 * RATE)
	samples = np.zeros(step * (len(notes) - 1) + len(t), np.float32)
	for i, note in enumerate(notes):
		samples[i * step:i * step + len(t)] += np.sin(2 * np.pi * note * t) * np.exp(-8 * t)
	return 0.15 * samples


def read_wav(path: Path) -> Sound:
	""" The samples of a PCM WAV file, scaled between -1 and 1.

	Raises:
		ValueError: The file is missing, is not a PCM WAV, or has 24-bit samples.
	"""
	try:
		with wave.open(str(path), "rb") as file:
			width, channels, rate = file.getsampwidth(), file.getnchannels(), file.getframerate()
			frames = file.readframes(file.getnframes())
	except (OSError, EOFError, wave.Error) as error:
		raise ValueError(f"{path.name} does not read: {error}") from error
	if width not in SAMPLE_TYPES:
		raise ValueError(f"{path.name} has {8 * width}-bit samples, where 8, 16 or 32 are read")

	samples = np.frombuffer(frames, SAMPLE_TYPES[width]).astype(np.float32)
	if width == 1:
		samples = samples - 128
	samples /= float(2 ** (8 * width - 1))
	return Sound(samples.reshape(-1, channels) if channels > 1 else samples, rate)


def sound_of(folder: modules.Folder, cue: str) -> Sound:
	""" The sound the manifest of `folder` gives for `cue`.

	Raises:
		ValueError: It gives none, notes that are not numbers, or a WAV that does not read.
	"""
	value: object = folder.manifest.get(cue)
	match value:
		case str() as name:
			return read_wav(folder.path / name)
		case None:
			raise ValueError(f"its sounds.toml gives no {cue}")
		case _ if notes := notes_of(value):
			return Sound(bell(*notes), RATE)
		case other:
			raise ValueError(f"its {cue} is {other!r}, neither a WAV file nor a list of notes in Hz")


def notes_of(value: object) -> tuple[float, ...]:
	""" The notes in Hz a manifest's list gives, none when it is not a list of numbers.

	>>> notes_of([440, 660.5]), notes_of(["la"]), notes_of([]), notes_of("done.wav")
	((440.0, 660.5), (), (), ())
	"""
	items: list[object] = cast(list[object], value) if isinstance(value, list) else []
	notes = tuple(float(item) for item in items if isinstance(item, int | float) and not isinstance(item, bool))
	return notes if len(notes) == len(items) else ()


def read(folder: modules.Folder) -> Pack:
	""" The pack of a data folder.

	Raises:
		ValueError: Why the pack is broken: no license, a cue missing, or a sound that does not read.
	"""
	license = modules.licensed(folder)
	sounds = {cue: sound_of(folder, cue) for cue in CUES}
	manifest = folder.manifest
	return Pack(folder.id, folder.path, str(manifest.get("name") or folder.id), str(manifest.get("author") or ""), license, sounds)


def load(id: str) -> Pack:
	""" The pack called `id`, or the default one, with a problem told, when it is missing or broken. """
	return modules.chosen("sounds", id, DEFAULT, read)


def use(id: str) -> Pack:
	""" Makes the pack called `id` the one she rings, and returns it. """
	CURRENT[:] = [load(id)]
	return CURRENT[0]


def current() -> Pack:
	""" The pack she rings, the default one until `use` picks another. """
	if not CURRENT:
		CURRENT.append(load(DEFAULT))
	return CURRENT[0]


def available() -> list[tuple[str, str]]:
	""" The packs found, by id, with the name the menu shows, those that do not read left out. """
	return [(id, pack.name) for id, pack in modules.readable("sounds", read).items()]


# Constants
CURRENT: list[Pack] = []
""" The pack she rings, read as she first rings. """

