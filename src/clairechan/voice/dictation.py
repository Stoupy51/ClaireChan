""" Dictation: what the user says, typed where the keyboard focus is, as characters of their own whatever the keyboard layout. """
# Imports
import ctypes
import difflib
import itertools
import re
from collections.abc import Callable
from concurrent.futures import Future, ThreadPoolExecutor, wait
from ctypes import wintypes
from dataclasses import dataclass, field

import numpy as np

from clairechan.config import TRANSCRIBING_S
from clairechan.voice.audio import Audio, ends_silent, has_voice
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
LIVE_FRAMES: int = 16
""" New sound (0.5 s) past which a dictation still held is transcribed again. """
REWRITE_WORDS: int = 3
""" How many words more than were typed a later transcription may hold before the last typed one. """
DICTATION_PROMPT: str = "Claude, Claude Code, Opus, Sonnet, Haiku, Claire."
""" Given to Whisper as the sentence before a dictated phrase, so that it spells these names this way. """
NAMES_ECHO: re.Pattern[str] = re.compile(r",? *\bSonnet,? Haiku,? Claire\b")
""" The end of that list, which Whisper goes on writing after one of its names is said. """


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
	""" The words of the transcription before that were not typed, but its last one. """
	typed: list[str] = field(default_factory=list[str])
	""" The words typed, or handed to be corrected and typed, which are never taken back. """
	typist: ThreadPoolExecutor | None = None
	""" The thread that corrects and types the sentences one after the other, started with the first one. """

	def follow(self, spoken: list[Audio], transcribing: Callable[[Audio, str], Future[tuple[str, str, float]]]) -> None:
		""" Types as a dictation goes, transcribing it again and again without ever keeping the microphone waiting.
		`transcribing` starts Whisper on a sound, told what to spell, and gives its transcription. """
		if self.pending:
			if not self.pending.done():
				return
			self.take(self.pending.result()[0])
		if len(spoken) - self.sent < LIVE_FRAMES:
			return

		self.sent = len(spoken)
		# Searched in the recent sound only, as the keys may be held long in silence before a word
		recent = spoken[-2 * LIVE_FRAMES:]
		self.voiced = self.voiced or has_voice(recent)
		if not self.voiced:
			return
		# Whisper hears a phrase faster and drops less of it than the whole dictation, so a silence ends one
		self.closes_at = len(spoken) if ends_silent(recent) else None
		self.pending = transcribing(np.concatenate(spoken[self.start:]), DICTATION_PROMPT)

	def close(self) -> None:
		""" Types the phrase a pause ended, once its transcription is there, before the one the release ends. """
		if self.pending and self.closes_at is not None:
			wait([self.pending], TRANSCRIBING_S)
			if self.pending.done():
				self.take(self.pending.result()[0])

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
		words = untyped(self.typed, text.split()[:-1])
		agreed = len(list(itertools.takewhile(lambda pair: pair[0] == pair[1], zip(self.heard, words, strict=False))))
		if self.correct:
			agreed = next((end for end in range(agreed, 0, -1) if words[end - 1].endswith(SENTENCE_ENDS)), 0)
		self.heard = words[agreed:]
		self.type_words(words[:agreed])

	def end(self, text: str) -> None:
		""" Types what the transcription of the whole phrase holds past the words already typed, and starts the next phrase. """
		self.type_words(untyped(self.typed, text.split()))
		self.heard, self.typed = [], []

	def finish(self, text: str) -> None:
		""" Ends the last phrase, on release, and returns once every phrase is typed. """
		self.end(text)
		if self.typist:
			self.typist.shutdown()

	def type_words(self, words: list[str]) -> None:
		if not words:
			return
		self.typed += words
		if not self.correct:
			type_text(f"{' '.join(words)} ")
			return
		self.typist = self.typist or ThreadPoolExecutor(1, "dictation")
		self.typist.submit(type_corrected, self.correct, " ".join(words))


# Functions
def untyped(typed: list[str], words: list[str]) -> list[str]:
	""" The words of a new transcription past those already typed, found by what they say rather than by how many they are,
	as Whisper may add or drop words among those it heard before.

	>>> untyped("On ira là où je veux".split(), "On ira où je veux, demain.".split())
	['demain.']
	>>> untyped("Il y a".split(), "Il y en a deux".split())
	['deux']
	"""
	said, heard = ([re.sub(r"\W", "", word.casefold()) for word in each] for each in (typed, words[:len(typed) + REWRITE_WORDS]))
	matches = difflib.SequenceMatcher(None, said, heard, autojunk=False).get_matching_blocks()
	# The last match is followed by an empty one marking both ends, which shifts nothing
	shift = matches[-2].b - matches[-2].a if len(matches) > 1 else 0
	return words[len(typed) + shift:]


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

