""" The music of the demo video, a groove its chapters land on, and the mix of her chimes and voice over it. """
# Imports
import wave
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from clairechan.face.sounds import RATE

# Constants
type Mono = np.ndarray[tuple[int], np.dtype[np.float32]]
type Stereo = np.ndarray[tuple[int, int], np.dtype[np.float32]]
BEAT_S: float = 0.5
""" 120 beats a minute, four to a bar. """
CHORDS: tuple[tuple[float, tuple[float, ...]], ...] = (
	(55.00, (220.00, 261.63, 329.63, 392.00)), (43.65, (174.61, 220.00, 261.63, 329.63)),
	(65.41, (261.63, 329.63, 392.00, 493.88)), (49.00, (196.00, 246.94, 293.66, 329.63)),
)
""" A bar each, in Hz, the bass then the chord: Am7, Fmaj7, Cmaj7 and G6, the key of her chimes. """
ARPEGGIO: tuple[int, ...] = (0, 2, 1, 3, 2, 1, 3, 2)
""" The notes of the chord the pluck plays on each eighth of a bar, an octave up. """
DUCKED: float = 0.3
""" The music's loudness under her voice. """
DUCK_S: float = 0.25
RNG: np.random.Generator = np.random.default_rng(7)


# Classes
@dataclass(frozen=True)
class Song:
	""" When the groove plays: from the first chapter's beat to the outro, each chapter landing with a hit. """
	hits: tuple[float, ...]
	outro: float
	seconds: float


# Functions
def beat_after(seconds: float) -> float:
	""" The first beat at or after `seconds`.

	>>> beat_after(1.0), beat_after(1.2)
	(1.0, 1.5)
	"""
	return float(np.ceil(seconds / BEAT_S - 1e-9) * BEAT_S)


def mix(song: Song, sounds: list[tuple[float, Mono]], ducks: list[tuple[float, float]]) -> Stereo:
	""" The music, ducked while her voice speaks between each pair of `ducks`, with her chimes and voice over it, in stereo. """
	mixed = music(song)
	now = np.arange(len(mixed)) / RATE
	gain = np.ones(len(mixed), np.float32)
	for start, end in ducks:
		under = np.clip(np.minimum(now - start + DUCK_S, end + DUCK_S - now) / DUCK_S, 0, 1)
		gain = np.minimum(gain, 1 - (1 - DUCKED) * under).astype(np.float32)
	mixed *= gain[:, None]
	for at, sound in sounds:
		add(mixed, at, np.stack([sound, sound], axis=1))
	return mixed


def music(song: Song) -> Stereo:
	""" A pad and a plucked arpeggio all along, with drums and a bass while the groove plays, the rest pumping under each kick. """
	samples = round(song.seconds * RATE)
	bass, drums, pump = groove(song, samples)
	fade = np.minimum(1.0, np.minimum(np.arange(samples) / (0.4 * RATE), (samples - np.arange(samples)) / (2.0 * RATE)))
	return (0.32 * ((melody(song, samples) + bass) * pump[:, None] + drums) * fade[:, None]).astype(np.float32)


def eighths(song: Song) -> list[tuple[int, int, float]]:
	""" Each eighth of the song: its bar, its place in the bar, and when it starts. """
	return [(round(at // (4 * BEAT_S)), index % 8, at) for index, at in enumerate(np.arange(0.0, song.seconds, BEAT_S / 2))]


def melody(song: Song, samples: int) -> Stereo:
	track = np.zeros((samples, 2), np.float32)
	for bar, eighth, at in eighths(song):
		chord = CHORDS[bar % len(CHORDS)][1]
		if eighth == 0:
			add(track, at, 0.2 * pan(pad(chord, 4 * BEAT_S + 2.0), 0.0))
		add(track, at, 0.16 * pan(pluck(2 * chord[ARPEGGIO[eighth]]), 0.35 if eighth % 2 else -0.35))
	return track


def groove(song: Song, samples: int) -> tuple[Stereo, Stereo, Mono]:
	""" The bass and the drums from the first hit to the outro, and the gain each kick pumps the rest down to. """
	bass, drums = np.zeros((samples, 2), np.float32), np.zeros((samples, 2), np.float32)
	pump = np.ones(samples, np.float32)
	ducked = (1 - 0.45 * np.exp(-seconds_of(0.2) / 0.07)).astype(np.float32)
	start = song.hits[0] if song.hits else song.seconds
	for bar, eighth, at in eighths(song):
		if not start <= at < song.outro:
			continue
		root = CHORDS[bar % len(CHORDS)][0]
		add(bass, at, 0.5 * pan(pluck_bass(root * (2 if eighth in (3, 7) else 1)), 0.0))
		add(drums, at, 0.75 * pan(kick(), 0.0) if eighth % 2 == 0 else 0.12 * pan(hat(), 0.25))
		if eighth in (2, 6):
			add(drums, at, 0.28 * pan(clap(), -0.1))
		if eighth % 2 == 0:
			first = round(at * RATE)
			pump[first:first + len(ducked)] = ducked[:samples - first]

	for hit in song.hits:
		add(drums, hit - 0.6, 0.22 * pan(riser(0.6), 0.0))
		add(drums, hit, 0.6 * pan(impact(), 0.0))
	return bass, drums, pump


def add(track: Stereo, at: float, sound: Stereo) -> None:
	first = round(at * RATE)
	last = min(len(track), first + len(sound))
	if 0 <= first < last:
		track[first:last] += sound[:last - first]


def pan(sound: Mono, side: float) -> Stereo:
	""" The sound placed from the left (-1) to the right (1), at the same loudness wherever it is. """
	angle = (side + 1) * np.pi / 4
	return np.stack([sound * np.cos(angle), sound * np.sin(angle)], axis=1).astype(np.float32)


def seconds_of(duration: float) -> np.ndarray[tuple[int], np.dtype[np.float64]]:
	return np.arange(round(duration * RATE)) / RATE


def pad(chord: tuple[float, ...], duration: float) -> Mono:
	""" The chord held soft, fading in and out, each note slightly detuned against itself to widen it. """
	t = seconds_of(duration)
	envelope = np.clip(t / 0.8, 0, 1) ** 2 * np.clip((duration - t) / 1.6, 0, 1)
	tone = sum(np.sin(2 * np.pi * note * detune * t) for note in chord for detune in (0.997, 1.003))
	return (envelope * tone / len(chord)).astype(np.float32)


def pluck(note: float) -> Mono:
	t = seconds_of(0.5)
	tone = np.sin(2 * np.pi * note * t) + 0.35 * np.sin(4 * np.pi * note * t) + 0.12 * np.sin(6 * np.pi * note * t)
	return (np.clip(t / 0.004, 0, 1) * np.exp(-t / 0.16) * tone).astype(np.float32)


def pluck_bass(note: float) -> Mono:
	t = seconds_of(0.24)
	tone = np.sin(2 * np.pi * note * t) + 0.4 * np.sin(4 * np.pi * note * t) + 0.15 * np.sin(6 * np.pi * note * t)
	return (np.clip(t / 0.006, 0, 1) * np.clip((0.24 - t) / 0.04, 0, 1) * tone).astype(np.float32)


def kick() -> Mono:
	""" A sine falling from 160 to 45 Hz, with the click of its beater. """
	t = seconds_of(0.35)
	frequency = 45 + 115 * np.exp(-t / 0.035)
	body = np.sin(2 * np.pi * np.cumsum(frequency) / RATE) * np.exp(-t / 0.13)
	click = RNG.standard_normal(len(t)) * np.exp(-t / 0.002) * 0.3
	return (body + click).astype(np.float32)


def hat() -> Mono:
	t = seconds_of(0.06)
	return (np.diff(RNG.standard_normal(len(t) + 1)) * np.exp(-t / 0.014) * 0.5).astype(np.float32)


def clap() -> Mono:
	""" Three quick bursts of noise, then a short tail, as hands clapped together do. """
	t = seconds_of(0.25)
	bursts = sum(np.exp(-np.clip(t - start, 0, None) / 0.004) * (t >= start) for start in (0.0, 0.011, 0.022))
	envelope = np.maximum(bursts, np.exp(-np.clip(t - 0.022, 0, None) / 0.07) * (t >= 0.022))
	noise = np.diff(RNG.standard_normal(len(t) + 1))
	return (np.convolve(noise, np.ones(4) / 4, mode="same") * envelope).astype(np.float32)


def riser(duration: float) -> Mono:
	""" Noise swelling to the beat it leads to. """
	t = seconds_of(duration)
	return (np.diff(RNG.standard_normal(len(t) + 1)) * (t / duration) ** 3 * 0.5).astype(np.float32)


def impact() -> Mono:
	""" A low boom under a soft crash, which marks a chapter. """
	t = seconds_of(1.2)
	boom = np.sin(2 * np.pi * np.cumsum(38 + 40 * np.exp(-t / 0.08)) / RATE) * np.exp(-t / 0.35)
	crash = np.diff(RNG.standard_normal(len(t) + 1)) * np.exp(-t / 0.4) * 0.25
	return (boom + crash).astype(np.float32)


def write_wav(path: Path, mixed: Stereo) -> None:
	with wave.open(str(path), "wb") as file:
		file.setnchannels(2)
		file.setsampwidth(2)
		file.setframerate(RATE)
		file.writeframes((np.clip(2.0 * mixed, -1, 1) * 32767).astype(np.int16).tobytes())

