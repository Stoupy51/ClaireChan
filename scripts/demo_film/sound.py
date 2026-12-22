""" The film's soundtrack, all synthesized: a soft lo-fi tune that follows the acts, and a sound for each cue of the acts.

The bells of a wake, of a task done and of her chimes are the notes of ClaireChan's default ones.
"""
# Imports
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np
from numpy.typing import NDArray

# Constants
RATE: int = 44100
BAR: float = 3.0
""" Seconds of a bar, four beats of 0.75 s. """
CHORDS: tuple[tuple[int, ...], ...] = ((53, 57, 60, 64), (52, 55, 59, 62), (50, 53, 57, 64), (48, 52, 55, 59))
""" Fmaj7, Em7, Dm9 and Cmaj7, as MIDI notes. """
DREAM_CHORDS: tuple[tuple[int, ...], ...] = ((46, 53, 57, 62), (45, 52, 55, 60), (43, 50, 53, 58, 57))
""" Bbmaj7, Am7 and Gm9, held while she dreams. """
PENTATONIC: tuple[int, ...] = (72, 74, 77, 79, 81, 84, 86, 89)
WAKE: tuple[float, ...] = (880.0, 1318.5)
DONE: tuple[float, ...] = (1046.5, 1318.5, 1568.0)

type Wave = NDArray[np.float64]


# Functions
def write(cues: list[tuple[float, str]], acts: list[float], out: Path) -> None:
	""" Writes the soundtrack as a stereo WAV.

	Args:
		cues: (second, kind) of each sound, in film time.
		acts: Seconds of each of the five acts, which the music changes with.
	"""
	total: float = sum(acts)
	music: Wave = score(acts)
	effects: Wave = np.zeros_like(music)
	noise = np.random.default_rng(7)
	counts: dict[str, int] = {}
	for second, kind in sorted(cues):
		index: int = counts.get(kind, 0)
		counts[kind] = index + 1
		sound, level = SOUNDS[kind](index, noise)
		# Spread a little left and right, alternately
		pan: float = 0.5 + (0.18 if len(counts) % 2 else -0.18)
		mix(effects, sound * level, second, pan)

	music *= 0.8
	effects *= 0.8
	mixed: Wave = music + effects + reverb(music * 0.25 + effects * 0.22, noise)
	fade: Wave = np.ones(len(mixed))
	fade[: RATE // 4] = np.linspace(0, 1, RATE // 4)
	fade[int((total - 1.6) * RATE) :] = np.linspace(1, 0, len(fade) - int((total - 1.6) * RATE))
	mixed = np.tanh(mixed * fade[:, None] * 1.1)
	samples: NDArray[np.int16] = (mixed / max(1e-9, float(np.abs(mixed).max())) * 0.89 * 32767).astype(np.int16)

	with wave.open(str(out), "wb") as file:
		file.setnchannels(2)
		file.setsampwidth(2)
		file.setframerate(RATE)
		file.writeframes(samples.tobytes())


def score(acts: list[float]) -> Wave:
	""" The tune: a drone while the terminal waits, a beat once Claire is there, pads alone while she dreams, then the morning. """
	total: float = sum(acts)
	opening, voice, jobs, dream, _ = acts
	begins: float = opening + voice + jobs
	morning: float = begins + dream
	track: Wave = np.zeros((int(total * RATE), 2))
	noise = np.random.default_rng(11)

	for note in (38, 45):
		mix(track, pad(note, 3.4, attack=0.8) * 0.16, 0.0, 0.5)
	for note in CHORDS[0]:
		mix(track, pad(note + 12, opening - 2.4, attack=0.5) * 0.09, 2.9, 0.5)

	for bar, start in enumerate(np.arange(opening, begins - 0.1, BAR).tolist()):
		chord: tuple[int, ...] = CHORDS[bar % len(CHORDS)]
		groove(track, start, chord, min(BAR, begins - start), noise)
		# The jobs add a plucked arpeggio over the chords
		if start >= opening + voice - 0.1:
			arpeggio(track, start, chord, begins)

	lullaby(track, begins, morning)
	for bar, start in enumerate(np.arange(morning, total - 4.5, BAR)):
		groove(track, float(start), CHORDS[(3, 0)[bar % 2]], BAR, noise)
	for place, note in enumerate((41, 53, 57, 60, 64, 67)):
		mix(track, pad(note, 4.6, attack=0.15) * 0.1, total - 4.5, 0.2 + 0.12 * place)
	return track


def arpeggio(track: Wave, start: float, chord: tuple[int, ...], end: float) -> None:
	for step in range(8):
		moment: float = start + step * 0.375
		if moment < end:
			mix(track, pluck(hertz(chord[(step * 3) % len(chord)] + 24), 0.5) * 0.07, moment, 0.3 + 0.4 * (step % 2))


def lullaby(track: Wave, start: float, end: float) -> None:
	""" The dream: held pads and a few bells, without a beat. """
	held: float = (end - start) / len(DREAM_CHORDS)
	for index, chord in enumerate(DREAM_CHORDS):
		for place, note in enumerate(chord):
			mix(track, pad(note, held + 1.0, attack=0.9) * 0.11, start + index * held, 0.25 + 0.15 * place)
	for step, note in enumerate((81, 77, 74, 79, 72, 76, 81, 84)):
		mix(track, bell(hertz(note), 1.6) * 0.07, start + 1.4 + step, 0.3 + 0.4 * (step % 2))


def groove(track: Wave, start: float, chord: tuple[int, ...], seconds: float, noise: np.random.Generator) -> None:
	""" One bar of the beat: electric piano on 1 and the and of 2, bass, a soft kick on 1 and 3, brushes on the off beats. """
	for place, note in enumerate(chord):
		mix(track, piano(hertz(note), 2.0) * 0.075, start + place * 0.012, 0.35 + 0.1 * place)
		if seconds > 1.2:
			mix(track, piano(hertz(note), 1.4) * 0.045, start + 1.125 + place * 0.012, 0.35 + 0.1 * place)
	mix(track, pad(chord[0] - 12, seconds, attack=0.02) * 0.17, start, 0.5)
	for beat in np.arange(0, seconds, 0.75):
		if round(float(beat) / 0.75) % 2 == 0:
			mix(track, kick() * 0.22, start + float(beat), 0.5)
		mix(track, hiss(0.07, noise) * 0.035, start + float(beat) + 0.375, 0.65)


def mix(track: Wave, sound: Wave, second: float, pan: float) -> None:
	start: int = int(second * RATE)
	end: int = min(len(track), start + len(sound))
	if end > start:
		track[start:end, 0] += sound[: end - start] * (1 - pan)
		track[start:end, 1] += sound[: end - start] * pan


def reverb(sends: Wave, noise: np.random.Generator) -> Wave:
	""" A small room: each channel convolved with its own decaying noise. """
	length: int = int(1.3 * RATE)
	decay: Wave = np.exp(-np.arange(length) / (0.28 * RATE))
	size: int = len(sends) + length
	wet: Wave = np.zeros_like(sends)
	for channel in range(2):
		impulse: Wave = noise.standard_normal(length) * decay
		impulse /= np.sqrt(np.sum(impulse**2))
		wet[:, channel] = np.fft.irfft(np.fft.rfft(sends[:, channel], size) * np.fft.rfft(impulse, size), size)[: len(sends)]
	return wet


def hertz(note: int) -> float:
	""" Frequency of a MIDI note.

	>>> hertz(69), hertz(81)
	(440.0, 880.0)
	"""
	return 440.0 * 2 ** ((note - 69) / 12)


def times(seconds: float) -> Wave:
	return np.arange(int(seconds * RATE)) / RATE


def envelope(seconds: float, attack: float, decay: float) -> Wave:
	moment: Wave = times(seconds)
	return np.minimum(1, moment / attack) * np.exp(-moment / decay) * np.minimum(1, (seconds - moment) / 0.02)


def pad(note: int, seconds: float, attack: float) -> Wave:
	moment: Wave = times(seconds)
	frequency: float = hertz(note)
	# Three slightly detuned voices, which shimmer
	voices: Wave = np.sin(2 * np.pi * frequency * np.outer((0.997, 1.0, 1.004), moment)).mean(axis=0)
	voices += 0.25 * np.sin(4 * np.pi * frequency * moment)
	return voices * np.minimum(1, moment / attack) * np.minimum(1, (seconds - moment) / min(0.8, seconds / 3))


def piano(frequency: float, seconds: float) -> Wave:
	""" An electric piano: a sine bent by a second one that dies fast. """
	moment: Wave = times(seconds)
	bent: Wave = 1.4 * np.exp(-moment / 0.25) * np.sin(2 * np.pi * frequency * moment)
	return np.sin(2 * np.pi * frequency * moment + bent) * envelope(seconds, 0.008, 0.7)


def bell(frequency: float, seconds: float) -> Wave:
	moment: Wave = times(seconds)
	partials: Wave = np.zeros_like(moment)
	for ratio, level in ((1.0, 1.0), (2.01, 0.45), (3.02, 0.2)):
		partials += level * np.sin(2 * np.pi * frequency * ratio * moment) * np.exp(-moment * ratio / 0.55)
	return partials * envelope(seconds, 0.004, 1.2)


def pluck(frequency: float, seconds: float) -> Wave:
	moment: Wave = times(seconds)
	return (np.sin(2 * np.pi * frequency * moment) + 0.3 * np.sin(6 * np.pi * frequency * moment)) * envelope(seconds, 0.003, 0.11)


def kick() -> Wave:
	moment: Wave = times(0.3)
	return np.sin(2 * np.pi * (48 * moment + 70 * 0.04 * (1 - np.exp(-moment / 0.04)))) * envelope(0.3, 0.004, 0.11)


def hiss(seconds: float, noise: np.random.Generator) -> Wave:
	white: Wave = noise.standard_normal(int(seconds * RATE))
	return np.diff(white, prepend=0.0) * envelope(seconds, 0.004, seconds / 3)


def glide(start: float, end: float, seconds: float) -> Wave:
	""" A sine sliding from one pitch to another. """
	frequencies: Wave = np.geomspace(start, end, int(seconds * RATE))
	return np.sin(2 * np.pi * np.cumsum(frequencies) / RATE)


def whoosh(seconds: float, noise: np.random.Generator) -> Wave:
	""" Air going by: noise through two low-passes that open then close. """
	white: list[float] = noise.standard_normal(int(seconds * RATE)).tolist()
	swell: list[float] = np.sin(np.pi * np.linspace(0, 1, len(white))).tolist()
	smoothed: list[float] = []
	first: float = 0.0
	second: float = 0.0
	for sample, level in zip(white, swell, strict=True):
		opening: float = 0.02 + 0.2 * level**2
		first += opening * (sample - first)
		second += opening * (first - second)
		smoothed.append(second * level**2)
	return np.array(smoothed)


def chime(notes: tuple[float, ...]) -> Wave:
	""" Bells rung one after the other. """
	out: Wave = np.zeros(int((0.11 * len(notes) + 1.3) * RATE))
	for index, note in enumerate(notes):
		start: int = int(0.11 * index * RATE)
		ring: Wave = bell(note, 1.3)
		out[start : start + len(ring)] += ring
	return out


# Each kind of cue gives its sound and level, told how many of its kind came before it
SOUNDS: dict[str, Callable[[int, np.random.Generator], tuple[Wave, float]]] = {
	"tick": lambda index, noise: (hiss(0.03, noise) + pluck(1500 if index % 2 else 2000, 0.06)[: int(0.03 * RATE)], 0.22),
	"whoosh": lambda _, noise: (whoosh(0.9, noise), 0.55),
	"swish": lambda _, noise: (whoosh(0.45, noise), 0.35),
	"wake": lambda _, __: (chime(WAKE), 0.24),
	"done": lambda _, __: (chime(DONE), 0.22),
	"pop": lambda _, __: (glide(760, 330, 0.11) * envelope(0.11, 0.004, 0.05), 0.4),
	"click": lambda _, noise: (hiss(0.04, noise) + glide(220, 90, 0.04), 0.4),
	"rise": lambda _, __: (glide(260, 620, 0.6) * np.sin(np.pi * np.linspace(0, 1, int(0.6 * RATE))), 0.09),
	"listen": lambda _, __: (chime((659.3, 880.0)), 0.13),
	"land": lambda index, _: (pluck(hertz(PENTATONIC[index % len(PENTATONIC)]), 0.45), 0.24),
	"type": lambda _, noise: (hiss(0.018, noise), 0.14),
	"word": lambda _, __: (bell(1174.7, 0.9), 0.24),
	"blip": lambda index, _: (pluck(hertz(PENTATONIC[index % len(PENTATONIC)] + 12), 0.3), 0.24),
	"sparkle": lambda _, __: (chime((2093.0, 2637.0, 3136.0, 3951.0)), 0.07),
	"notify": lambda _, __: (chime((987.8, 1318.5)), 0.3),
	"night": lambda _, noise: (pad(38, 2.6, attack=1.2) + 0.5 * whoosh(2.6, noise), 0.22),
	"dream": lambda _, __: (chime((587.3, 880.0, 1174.7)), 0.14),
	"merge": lambda _, __: (chime((880.0, 1318.5)), 0.12),
	"star": lambda index, _: (bell(hertz(PENTATONIC[index % len(PENTATONIC)] + 12), 1.0), 0.13),
	"sunrise": lambda _, __: (glide(196, 392, 1.4) * np.sin(np.pi * np.linspace(0, 1, int(1.4 * RATE))) , 0.17),
	"bright": lambda _, __: (chime((523.3, 784.0, 1046.5, 1318.5)), 0.15),
	"chord": lambda _, __: (chime((698.5, 880.0, 1046.5, 1318.5, 1568.0)), 0.16),
}

