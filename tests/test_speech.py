""" Her voice: the lines it says, switched on and off, and its wait for the user's keys. """
# Imports
import queue
import threading
import time
from collections.abc import Callable, Iterator
from typing import Self, override
from unittest.mock import MagicMock

import numpy as np
import pytest
from listening import listener, voiced
from waiting import eventually

from clairechan.voice import listener as listener_module, speech as speech_module
from clairechan.voice.audio import Audio
from clairechan.voice.engines import Spoken, Synthesizer
from clairechan.voice.listener import Listener
from clairechan.voice.speech import Voice


# Classes
class FakeSynthesizer(Synthesizer):
	""" An engine that records being readied and stopped, and says each sentence as a fifth of a second of silence. """

	def __init__(self, starting: Callable[[], None] = lambda: None) -> None:
		self.starting = starting
		self.readied: list[int] = []
		self.stopped = 0

	@override
	def ready(self, style: int) -> None:
		self.starting()
		self.readied.append(style)

	@override
	def synthesize(self, text: str, style: int) -> Spoken:
		return Spoken(np.zeros(4800, np.float32), 24000, ((0.0, "a"), (0.1, "")))

	@override
	def stop(self) -> None:
		self.stopped += 1


class Speaker:
	""" The sound device her voice opens, which tells when she makes a sound. """

	def __init__(self, played: threading.Event) -> None:
		self.played = played

	def __enter__(self) -> Self:
		return self

	def __exit__(self, *_error: object) -> None:
		return None

	def write(self, _sound: object) -> None:
		self.played.set()


# Functions
def test_ending_her_voice_ends_the_threads_that_translate_and_say_her_lines() -> None:
	before = set(threading.enumerate())
	voice = Voice(None, 1.0)
	started = set(threading.enumerate()) - before
	assert len(started) == 2
	voice.end()
	eventually(lambda: not any(thread.is_alive() for thread in started), "her threads to end")


def test_her_voice_switched_off_hushes_her_and_stops_its_processes() -> None:
	voice = Voice(None, 1.0)
	engine, translator = FakeSynthesizer(), MagicMock()
	voice.synthesizer, voice.translator.process = engine, translator  # pyright: ignore[reportAttributeAccessIssue]
	voice.on = True
	voice.switch(on=False, style=1)
	assert engine.stopped == 1
	translator.kill.assert_called_once_with()


def test_an_engine_still_starting_when_her_voice_is_switched_off_is_stopped() -> None:
	voice = Voice(None, 1.0)
	voice.on = True
	voice.synthesizer = engine = FakeSynthesizer(lambda: voice.switch(on=False, style=1))
	voice.ready_engine(1)
	assert engine.readied == [1]
	assert engine.stopped == 2
	# The callback holds the voice that holds the engine: a cycle the cyclic GC would free on any thread
	engine.starting = lambda: None


def test_her_voice_switched_on_again_readies_the_engine_with_her_style() -> None:
	voice = Voice(None, 1.0)
	voice.synthesizer = engine = FakeSynthesizer()
	voice.switch(on=True, style=7)
	voice.switch(on=True, style=7)
	eventually(lambda: engine.readied, "the engine to be readied")
	assert engine.readied == [7]


def speaking_voice(ears: Listener, monkeypatch: pytest.MonkeyPatch) -> tuple[Voice, threading.Event]:
	""" Her voice on, waiting for `ears`, with the translator, the engine and the sound device replaced at their boundary. """
	played = threading.Event()

	def speaker(**_settings: object) -> Speaker:
		return Speaker(played)

	def spoken(text: str, translate: object) -> str:
		return "こんにちは。"

	monkeypatch.setattr(speech_module, "spoken", spoken)
	monkeypatch.setattr(speech_module.sd, "OutputStream", speaker)
	voice = Voice(None, 1.0, ears.wait_for_user)
	voice.synthesizer = FakeSynthesizer()
	voice.on = True
	return voice, played


def test_her_lines_are_dropped_while_her_voice_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
	voice, played = speaking_voice(listener([], monkeypatch), monkeypatch)
	voice.on = False
	voice.say("Hello.", 1)
	assert not played.wait(0.3)
	voice.on = True
	voice.say("Hello again.", 1)
	assert played.wait(5)


def test_a_line_hushed_just_after_her_voice_took_it_is_never_said(monkeypatch: pytest.MonkeyPatch) -> None:
	voice, _played = speaking_voice(listener([], monkeypatch), monkeypatch)

	class Hushing(queue.Queue[tuple[str, int, int] | None]):
		""" Her queue of lines, hushed as the thread that translates them has taken one, and then at the end of the lines. """
		taken = False

		@override
		def get(self, block: bool = True, timeout: float | None = None) -> tuple[str, int, int] | None:
			if self.taken:
				return None
			line = super().get(block, timeout)
			self.taken = True
			voice.hush()
			return line

	voice.lines, voice.translated_lines = Hushing(), queue.Queue()
	voice.say("Hello.", 1)
	voice.translate_lines(None)
	assert voice.translated_lines.empty()


def test_a_line_ready_while_the_keys_are_held_waits_until_what_they_held_is_handled(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	ears = listener(sent, monkeypatch)
	voice, played = speaking_voice(ears, monkeypatch)
	frame: Audio = np.zeros(160, np.float32)

	def transcribe(whisper: object, audio: Audio, language: str | None, _spelled: str = "") -> tuple[str, str, float]:
		assert not played.wait(0.3), "She spoke before the held request was handled"
		return "Quelle heure est-il ?", "fr", 1.0

	def frames() -> Iterator[Audio]:
		ears.holding.set()
		ears.press()
		voice.say("Hello.", 1)
		yield frame
		assert not played.wait(0.5), "She spoke while the keys were held"
		ears.holding.clear()
		yield frame

	monkeypatch.setattr(listener_module, "transcribe", transcribe)
	monkeypatch.setattr(listener_module, "has_voice", voiced)
	list(ears.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	assert sent == ["Quelle heure est-il ?"]
	assert played.wait(5)


def test_a_press_too_short_for_the_microphone_to_see_keeps_her_quiet_only_until_its_next_sound(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	ears = listener([], monkeypatch)
	voice, played = speaking_voice(ears, monkeypatch)
	ears.press()
	voice.say("Hello.", 1)
	assert not played.wait(0.3)
	list(ears.held_apart(iter([np.zeros(160, np.float32)]), whisper=None))  # pyright: ignore[reportArgumentType]
	assert played.wait(5)


def test_her_voice_stops_waiting_for_ears_that_never_handle_the_keys_once_they_are_released(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	ears = listener([], monkeypatch)
	monkeypatch.setattr(listener_module, "HANDLING_S", 0.2)
	ears.holding.set()
	ears.press()
	threading.Timer(0.3, ears.holding.clear).start()
	started = time.monotonic()
	ears.wait_for_user()
	assert 0.4 < time.monotonic() - started < 3

