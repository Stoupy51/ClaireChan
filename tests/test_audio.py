""" The microphone and speaker streams, opened again when they stall or fail. """
# Imports
import itertools
from typing import Self

import numpy as np
import pytest

from clairechan.voice import audio
from clairechan.voice.audio import FRAME, RATE


# Classes
class Stream:
	""" A recorder of soundcard giving its frames then zeros, as a stalled stream does, or failing to open. """

	def __init__(self, frames: list[float], *, fails: bool = False) -> None:
		self.frames = iter(frames)
		self.fails = fails

	def __enter__(self) -> Self:
		if self.fails:
			raise RuntimeError("AUDCLNT_E_DEVICE_INVALIDATED")
		return self

	def __exit__(self, *_: object) -> None:
		pass

	def record(self, numframes: int) -> np.ndarray[tuple[int, int], np.dtype[np.float32]]:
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


def test_speakers_playing_nothing_keep_their_stream() -> None:
	device = Recorded([Stream([])], isloopback=True)
	count = 10 * round(audio.STALL_S * RATE / FRAME)
	assert levels(device, count) == [0.0] * count
	assert device.opened == 1

