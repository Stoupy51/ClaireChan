""" Dictation: what the user says, typed where the keyboard focus is, as characters of their own whatever the keyboard layout. """
# Imports
import ctypes
import itertools
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor
from ctypes import wintypes
from dataclasses import dataclass, field

from clairechan.voice.push_to_talk import CTRL, CTRL_KEYS, DOWN

# Constants
INPUT_KEYBOARD: int = 1
KEYEVENTF_EXTENDEDKEY: int = 0x1
""" Tells the right Ctrl from the left one. """
KEYEVENTF_KEYUP: int = 0x2
KEYEVENTF_UNICODE: int = 0x4
""" The event types a character rather than a key, given as one UTF-16 unit in `wScan`. """
RIGHT_CTRL: int = 0xA3
SENTENCE_ENDS: tuple[str, ...] = (".", "!", "?")
""" How a word Whisper ends a sentence with ends, up to which a corrected dictation types what it heard. """


# Classes
class KeyboardInput(ctypes.Structure):
	_fields_ = [
		("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
		("dwExtraInfo", ctypes.c_size_t),
	]


class Input(ctypes.Structure):
	""" `INPUT`, padded to the size of its mouse member, the largest, as `SendInput` refuses any other size. """
	_fields_ = [("type", wintypes.DWORD), ("ki", KeyboardInput), ("padding", ctypes.c_ubyte * 8)]


# Changes as the microphone thread feeds it transcriptions
@dataclass
class Dictation:
	""" What a dictation typed so far, out of the transcriptions of the phrase being said, whose sound grows until a pause.
	The microphone thread fills it.

	With `correct`, the words wait for the end of their sentence or phrase, which is corrected and typed on a thread of its own,
	so that the microphone never waits for Haiku.
	"""
	correct: Callable[[str], str] | None = None
	""" Gives a sentence back with the words Whisper misheard corrected, or as it is. """
	pending: Future[tuple[str, str, float]] | None = None
	""" The transcription running while the keys are still held. """
	closes_at: int | None = None
	""" The frame the pending transcription's sound ends on when a pause ends the phrase there, None while it only types along. """
	start: int = 0
	""" The first frame of the phrase being said: the sound before it is typed for good. """
	sent: int = 0
	""" How many frames of sound there were when it was last looked at. """
	voiced: bool = False
	""" Whether a voice was found in it, without which Whisper is left alone. """
	heard: list[str] = field(default_factory=list[str])
	""" The words of the transcription before, but its last one. """
	typed: int = 0
	""" How many words are typed, or handed to be corrected and typed, which are never taken back. """
	typist: ThreadPoolExecutor | None = None
	""" The thread that corrects and types the sentences one after the other, started with the first one. """

	def take(self, text: str) -> None:
		""" Types what the pending transcription heard, moving on to the next phrase when it heard a whole one. """
		if self.closes_at is None:
			self.hear(text)
		else:
			self.end(text)
			self.start, self.voiced = self.closes_at, False
		self.pending = self.closes_at = None

	def hear(self, text: str) -> None:
		""" Types the new words that this transcription and the one before agree on, but their last, which the sound may cut,
		and only up to the end of their last sentence when they are corrected. """
		words = text.split()[:-1]
		agreed = len(list(itertools.takewhile(lambda pair: pair[0] == pair[1], zip(self.heard, words, strict=False))))
		self.heard = words
		if self.correct:
			agreed = next((end for end in range(agreed, self.typed, -1) if words[end - 1].endswith(SENTENCE_ENDS)), self.typed)
		self.type_words(words[self.typed:agreed])

	def end(self, text: str) -> None:
		""" Types what the transcription of the whole phrase holds past the words already typed, and starts the next phrase. """
		self.type_words(text.split()[self.typed:])
		self.heard, self.typed = [], 0

	def finish(self, text: str) -> None:
		""" Ends the last phrase, on release, and returns once every phrase is typed. """
		self.end(text)
		if self.typist:
			self.typist.shutdown()

	def type_words(self, words: list[str]) -> None:
		if not words:
			return
		self.typed += len(words)
		if not self.correct:
			type_text(f"{' '.join(words)} ")
			return
		self.typist = self.typist or ThreadPoolExecutor(1, "dictation")
		self.typist.submit(type_corrected, self.correct, " ".join(words))


# Functions
def type_corrected(correct: Callable[[str], str], text: str) -> None:
	""" Types `text` once `correct` gave it back. """
	type_text(f"{correct(text)} ")


def type_text(text: str) -> None:
	""" Types `text` into the focused window.

	A Ctrl held would turn the characters into shortcuts, so it is lifted and put back around them,
	in a single `SendInput`, which lets no other input in between.
	"""
	held = [key for key in CTRL_KEYS - {CTRL} if ctypes.windll.user32.GetAsyncKeyState(key) & DOWN]
	sides = [(key, KEYEVENTF_EXTENDEDKEY if key == RIGHT_CTRL else 0) for key in held]
	events = [
		*(Input(INPUT_KEYBOARD, KeyboardInput(wVk=key, dwFlags=flags | KEYEVENTF_KEYUP)) for key, flags in sides),
		*(
			Input(INPUT_KEYBOARD, KeyboardInput(wScan=unit, dwFlags=flags))
			for unit in memoryview(text.encode("utf-16-le")).cast("H")
			for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
		),
		*(Input(INPUT_KEYBOARD, KeyboardInput(wVk=key, dwFlags=flags)) for key, flags in sides),
	]
	ctypes.windll.user32.SendInput(len(events), (Input * len(events))(*events), ctypes.sizeof(Input))

