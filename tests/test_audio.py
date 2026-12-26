""" The microphone and speaker streams, opened again when they stall or fail. """
# Imports
import itertools
from collections.abc import Sequence
from typing import Self

import numpy as np
import pytest

from clairechan.voice import audio
from clairechan.voice.audio import COMPARED, FRAME, RATE, Audio, Features


# Classes
class Stream:
	""" A recorder of soundcard giving its frames then zeros, as a stalled stream does, or failing to open. """

	def __init__(self, frames: Sequence[float | Features], *, fails: bool = False) -> None:
		self.frames = iter(frames)
		self.fails = fails

	def __enter__(self) -> Self:
		if self.fails:
			raise RuntimeError("AUDCLNT_E_DEVICE_INVALIDATED")
		return self

	def __exit__(self, *_: object) -> None:
		pass

	def record(self, numframes: int) -> Features:
		return np.full((numframes, 2), next(self.frames, 0.0), dtype=np.float32)


class Recorded:
	""" A device of soundcard whose successive streams are given, counting how many were opened. """

	def __init__(self, streams: list[Stream], *, isloopback: bool = False) -> None:
		self.name = self.id = "Microphone (RODE NT-USB)"
		self.isloopback = isloopback
		self.streams = iter(streams)
		self.opened = 0

	def recorder(self, samplerate: int, channels: int, blocksize: int) -> Stream:
		self.opened += 1
		return next(self.streams)


# Functions
def levels(device: Recorded, count: int) -> list[float]:
	return [float(frame[0]) for frame in itertools.islice(audio.recorded(lambda: device), count)]  # pyright: ignore[reportArgumentType]


def test_a_microphone_that_stalls_or_fails_is_opened_again(monkeypatch: pytest.MonkeyPatch) -> None:
	""" A stalled stream gives zeros for `STALL_S` before the next one opens, a failed one a single zero. """
	def rest(_seconds: float) -> None:
		pass

	monkeypatch.setattr(audio.time, "sleep", rest)
	stall = round(audio.STALL_S * RATE / FRAME)
	device = Recorded([Stream([0.5]), Stream([], fails=True), Stream([0.25])])
	assert levels(device, 1 + stall + 2) == [0.5, *[0.0] * stall, 0.0, 0.25]
	assert device.opened == 3


def test_a_device_that_keeps_failing_still_gives_frames_so_a_stopped_meeting_ends_its_thread(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	def rest(_seconds: float) -> None:
		pass

	monkeypatch.setattr(audio.time, "sleep", rest)
	device = Recorded([Stream([], fails=True)] * 3)
	assert levels(device, 3) == [0.0] * 3


def test_a_muted_microphone_is_warned_about_once_per_silence(caplog: pytest.LogCaptureFixture) -> None:
	""" Two silent streams, one that is heard before falling silent, and a last one: two silences. """
	stall = round(audio.STALL_S * RATE / FRAME)
	device = Recorded([Stream([]), Stream([]), Stream([0.5]), Stream([])])
	levels(device, 3 * stall + 2)
	assert device.opened == 4
	assert sum("silent for" in record.getMessage() for record in caplog.records) == 2


def test_a_change_of_windows_default_device_is_followed() -> None:
	stall = round(audio.STALL_S * RATE / FRAME)
	headset, speakers = Recorded([Stream([0.5] * 3 * stall)], isloopback=True), Recorded([Stream([0.25])], isloopback=True)
	speakers.id = "Speakers"
	heard: list[float] = []

	def default() -> Recorded:
		return speakers if len(heard) >= 10 else headset

	heard.extend(float(frame[0]) for frame in itertools.islice(audio.recorded(default), stall + 1))  # pyright: ignore[reportArgumentType]
	assert heard == [0.5] * stall + [0.25]


@pytest.mark.parametrize("shift", [2, 200, 1000], ids=["first-minute", "forty-minutes", "hours"])
def test_a_call_whose_channels_shifted_apart_loses_nothing_of_its_voice(shift: int) -> None:
	""" One second of a synthetic voice, its right channel ahead: every frame past the first half second is the left one's. """
	noise = np.random.default_rng(0).normal(size=RATE + shift)
	voice: Audio = np.convolve(noise, np.hanning(9), mode="same").astype(np.float32)
	sound = np.stack([voice[:RATE], voice[shift:]], axis=1)
	frames = [sound[start:start + FRAME] for start in range(0, RATE - FRAME + 1, FRAME)]
	device = Recorded([Stream(frames)], isloopback=True)

	heard = list(itertools.islice(audio.recorded(lambda: device), len(frames)))  # pyright: ignore[reportArgumentType]
	settled = COMPARED // FRAME
	assert np.array_equal(heard[settled:], [frame[:, 0] for frame in frames[settled:]])


def test_two_different_channels_are_averaged() -> None:
	left, right = np.random.default_rng(0).normal(size=(2, RATE)).astype(np.float32)
	# A voice in the middle over a music of its own on each side
	voice = 2 * np.random.default_rng(1).normal(size=RATE).astype(np.float32)
	sound = np.stack([voice + left, voice + right], axis=1)
	frames = [sound[start:start + FRAME] for start in range(0, RATE - FRAME + 1, FRAME)]
	device = Recorded([Stream(frames)], isloopback=True)
	heard = list(itertools.islice(audio.recorded(lambda: device), len(frames)))  # pyright: ignore[reportArgumentType]
	assert np.array_equal(heard, [frame.mean(axis=1) for frame in frames])


def test_speakers_playing_nothing_keep_their_stream() -> None:
	device = Recorded([Stream([])], isloopback=True)
	count = 10 * round(audio.STALL_S * RATE / FRAME)
	assert levels(device, count) == [0.0] * count
	assert device.opened == 1

