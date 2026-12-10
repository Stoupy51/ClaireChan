""" Her voice: each line she says, translated into spoken Japanese by Claude Haiku for a Japanese engine, then said by the engine of
the config's `voice_engine` (AivisSpeech by default, on the CPU, so that Whisper and games keep the GPU) with its vowels timed.

AivisSpeech says a sentence in 3 s, and Haiku translates one in 1 to 2 s.
"""
# Imports
import logging
import queue
import re
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import sounddevice as sd
import stouputils as stp
from numpy.typing import NDArray
from PySide6.QtCore import QObject, Signal

from clairechan.parts import part
from clairechan.voice import engines
from clairechan.voice.engines import Spoken, Synthesizer
from clairechan.voice.japanese import Translator, spoken, to_translate

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
SENTENCE: re.Pattern[str] = re.compile(r"[^。\uff01\uff1f!?\s][^。\uff01\uff1f!?]*[。\uff01\uff1f!?]*")
""" A sentence of a Japanese line, ended by 。 or a full-width or plain ! or ?, synthesized on its own to be said sooner. """
PLAIN_SENTENCE: re.Pattern[str] = re.compile(r"[^.!?\s][^.!?]*[.!?]*")
""" A sentence of a line in another language, for an engine that says it as it is. """
LANGUAGES: tuple[str, ...] = ("ja", "same")
""" What `voice_language` takes: her lines translated into Japanese, or said as they are written. """

CHUNK_S: float = 0.05
""" Sound written at a time, so that `Voice.hush` cuts a line within that much. """
FADE_S: float = 0.2
""" How long a hushed line takes to fade out. """


# Classes
@stp.inheritable
class Voice(QObject):
	""" Says her lines one at a time, each translated on a thread of its own while the one before it is said on another. """
	started = Signal(object)
	""" The `Vowels` of the sentence her voice starts saying. """

	def __init__(
		self, style: int | None, volume: float, wait_for_user: Callable[[], None] = lambda: None,
		engine: str = "", language: str = "ja", name: str = "Claire",
	) -> None:
		""" Readies the engine called `engine` with the voice of `style` and the translator,
		or leaves them to her first line when `style` is None.

		`wait_for_user` returns once the user is not talking to her: a line ready before then waits for it.
		`language` is "ja" to say her lines in Japanese, translated first, or "same" to say them as they are.
		`name` is her name, which the translator is told.
		"""
		super().__init__()
		self.volume = volume
		""" From 0 to 1, read at each piece of sound so that a line being said follows the slider. """
		self.wait_for_user = wait_for_user
		self.lines: queue.Queue[tuple[str, int, int] | None] = queue.Queue()
		self.translated_lines: queue.Queue[tuple[str, int, int] | None] = queue.Queue()
		""" Lines to say with their style and the `hushes` they came after, waiting for the line being said. """
		self.hushes = 0
		""" How many times she was hushed: a line from before the last time is dropped, translated or being said. """
		self.synthesizer: Synthesizer = engines.engine(engine)
		self.engine_name = engine
		self.language = language if language in LANGUAGES else "ja"
		self.translator = part("translator", Translator)(name=name)
		""" Translates a line said before in the same words again, whose sentences the engine then keeps. """
		self.on = style is not None
		""" Whether her voice is on, as `switch` last left it. """
		self.starting = threading.Lock()
		""" Held while the engine starts, so that two threads never start two. """
		threading.Thread(target=self.translate_lines, args=(style,), daemon=True).start()
		threading.Thread(target=self.say_lines, daemon=True).start()

	@property
	def translates(self) -> bool:
		""" Whether her lines go through the translator: a Japanese engine, and `language` "ja". """
		return self.synthesizer.japanese and self.language == "ja"

	def say(self, text: str, style: int) -> None:
		""" Says the text in the engine's style, once the line before it is said. A line still waiting is dropped for it.

		Nothing is said while her voice is off.
		"""
		if self.on:
			self.lines.put((text, style, self.hushes))

	def hush(self) -> None:
		""" Stops the line being said and drops those waiting. """
		for waiting in (self.lines, self.translated_lines):
			with waiting.mutex:
				waiting.queue.clear()
		self.hushes += 1

	def close(self) -> None:
		self.synthesizer.stop()
		self.translator.close()

	def switch(self, *, on: bool, style: int) -> None:
		""" Off, hushes her and stops the engine and the translator, which her next line starts again once she is on.
		On again, readies the engine with the voice of `style` on a thread, so that her next line does not wait for it. """
		if on == self.on:
			return
		self.on = on
		if on:
			threading.Thread(target=self.ready_engine, args=(style,), daemon=True).start()
			return
		self.hush()
		self.stop_processes()

	@stp.overridable
	def set_engine(self, name: str, language: str, style: int) -> None:
		""" Has her speak with the engine called `name` and in `language` from her next line, the line being said hushed. """
		language = language if language in LANGUAGES else "ja"
		if (name, language) == (self.engine_name, self.language):
			return
		self.hush()
		self.stop_processes()
		self.synthesizer = engines.engine(name)
		self.engine_name, self.language = name, language
		if self.on:
			threading.Thread(target=self.ready_engine, args=(style,), daemon=True).start()

	def set_name(self, name: str) -> None:
		""" Has the translator translate the lines of the character called `name` from her next line. """
		self.translator.rename(name)

	def end(self) -> None:
		""" Stops the engine and the translator, and the threads that translate and say her lines, once the line they take is done. """
		self.close()
		self.lines.put(None)
		self.translated_lines.put(None)

	def stop_processes(self) -> None:
		self.close()

	def ready_engine(self, style: int) -> None:
		""" Readies the engine with the voice of `style`, and stops it again if she was switched off while it started. """
		try:
			with self.starting:
				self.synthesizer.ready(style)
				if not self.on:
					self.synthesizer.stop()
		except Exception:
			LOG.exception("Could not ready her voice")

	def translate_lines(self, style: int | None) -> None:
		if style is not None:
			self.ready_engine(style)
			if self.translates:
				self.translator.start()
			# Switched off while they started
			if not self.on:
				self.stop_processes()
		while (line := self.lines.get()) is not None:
			text, style, hushes = line
			if not self.lines.empty():
				LOG.info("Not said, a newer line replaced it: %s", text)
				continue

			try:
				said = self.to_say(text)
			except Exception:
				LOG.exception("Could not translate: %s", text)
				continue
			if not said:
				LOG.warning("Not said, left untranslated: %s", text)
			elif hushes != self.hushes:
				LOG.info("Not said, hushed while translated: %s", said)
			else:
				self.translated_lines.put((said, style, hushes))

	@stp.overridable
	def to_say(self, text: str) -> str:
		""" What she says of a line: in Japanese for a Japanese engine, translated when `language` asks for it,
		else as it is written.
		"""
		if self.synthesizer.japanese:
			return spoken(text, self.translator if self.language == "ja" else lambda _text: "")
		return to_translate(text).strip()

	def say_lines(self) -> None:
		while (translated := self.translated_lines.get()) is not None:
			said, style, hushes = translated
			self.wait_for_user()
			if not self.translated_lines.empty() or hushes != self.hushes:
				LOG.info("Not said, hushed or replaced by a newer line: %s", said)
				continue
			LOG.info("Said: %s", said)
			try:
				self.speak(said, style, hushes)
			except Exception:
				LOG.exception("Could not say: %s", said)

	def speak(self, text: str, style: int, hushes: int) -> None:
		""" Says each sentence once it is synthesized, the next one being synthesized while it plays,
		in one stream at the rate of the first.
		"""
		with self.starting:
			self.synthesizer.ready(style)
		if self.hushes != hushes:
			return
		sentences = (SENTENCE if self.synthesizer.japanese else PLAIN_SENTENCE).findall(text)
		with ThreadPoolExecutor(max_workers=1) as synthesizer:
			pending = [synthesizer.submit(self.synthesizer.synthesize, sentence, style) for sentence in sentences]
			if not pending:
				return
			first = pending[0].result()
			with sd.OutputStream(samplerate=first.rate, channels=1, dtype="float32") as stream:
				for future in pending:
					if not self.play(future.result(), first.rate, stream, hushes):
						synthesizer.shutdown(cancel_futures=True)
						return

	def play(self, sentence: Spoken, rate: int, stream: sd.OutputStream, hushes: int) -> bool:
		""" Plays a sentence at `rate` on `stream`, False once she was hushed while saying it, its sound faded out. """
		sound = resampled(sentence.sound, sentence.rate, rate)
		chunk = round(CHUNK_S * rate)
		self.started.emit(sentence.timed())
		for start in range(0, len(sound), chunk):
			if self.hushes != hushes:
				fade = sound[start:start + round(FADE_S * rate)]
				stream.write(fade * np.linspace(1, 0, len(fade), dtype=np.float32) * np.float32(self.volume))
				return False
			stream.write(sound[start:start + chunk] * np.float32(self.volume))
		return True


# Functions
def resampled(sound: NDArray[np.float32], rate: int, target: int) -> NDArray[np.float32]:
	""" The sound at `target` samples per second, by linear interpolation, as it is when it already is.

	>>> resampled(np.array([0.0, 1.0], np.float32), 2, 4).tolist()
	[0.0, 0.3333333432674408, 0.6666666865348816, 1.0]
	"""
	if rate == target or not len(sound):
		return sound
	length = max(1, round(len(sound) * target / rate))
	return np.interp(np.linspace(0, len(sound) - 1, length), np.arange(len(sound)), sound).astype(np.float32)

