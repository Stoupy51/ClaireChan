""" The microphone's sentences, transcribed by Whisper and reduced to the requests spoken to her. """
# Imports
import logging
import re
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, wait

import numpy as np
import stouputils as stp
from PySide6.QtCore import QObject, Signal

from clairechan import i18n
from clairechan.config import FOLLOW_UP_S, TRANSCRIBING_S, Config
from clairechan.modules.characters import spelling
from clairechan.phrases import match_phrase
from clairechan.voice.audio import FRAME, GPU, RATE, Audio, Speech, Whisper, has_voice, load_whisper, utterances
from clairechan.voice.correction import Corrector, whisper_prompt
from clairechan.voice.dictation import Dictation
from clairechan.voice.push_to_talk import POLL_S
from clairechan.voice.wake import spot_wake

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
SENTENCES: re.Pattern[str] = re.compile(r"(?<=[.!?])\s+")
""" Whisper punctuates a pause, so a word said after one starts a sentence of its own even when the voice detector kept both. """
SPELLING: str = spelling("Claire")
""" Given to Whisper as the sentence before, so that it spells the wake phrase's name like this instead of as "clair" or "clear".

It continues with a word both languages share, so that Whisper does not write the bare wake phrase on noise.

Whisper still writes it back whole on some noise, or on a silent push to talk: `transcribe` drops that sentence. """
WORDS: re.Pattern[str] = re.compile(r"\w+")
HANDLING_S: float = 30.0
""" How long after the push to talk keys are released her voice waits at most for what they held to be handled,
so that ears that stopped, or that still load Whisper, never keep her quiet. """
LIVE_FRAMES: int = 16
""" New sound (0.5 s) past which a dictation still held is transcribed again. """
DICTATION_PROMPT: str = "Claude, Claude Code, Opus, Sonnet, Haiku, Claire."
""" Given to Whisper as the sentence before a dictated phrase, so that it spells these names this way. """


# Classes
@stp.inheritable
class Listener(QObject):
	""" Runs the microphone pipeline on its own thread and reports to the Qt thread through its signals. """
	woke = Signal()
	dictated = Signal(str)
	""" The request so far, while she waits for the rest of it. """
	heard = Signal(str)
	""" A request started after the wake phrase or alone within `FOLLOW_UP_S` of it.

	It ends with its done phrase, a pause, or at once when it is the phrase of a local action.
	"""
	cancelled = Signal()
	answered = Signal(bool)
	""" The user allowed (True) or refused (False) the permission request she is asking about. """
	replied = Signal(str)
	""" A sentence said while she asks Claude's questions, which her face matches against their options. """
	ears_broken = Signal(list)
	""" What is wrong with the ears the config asks for, in English, one line per problem. """
	held = Signal()
	""" The push to talk keys went down: she listens until they are released. """
	released = Signal()
	""" The push to talk keys went up: she stops listening, and transcribes what they held. """
	unheard = Signal()
	""" Whisper did not transcribe what the push to talk keys held within `TRANSCRIBING_S`, so it was dropped. """
	typing = Signal()
	""" Ctrl is held with the push to talk keys: what is said is typed into the focused window, and she stays out of the way. """

	def __init__(self, config: Config) -> None:
		super().__init__()
		self.config = config
		self.loaded = threading.Event()
		self.holding = threading.Event()
		""" Set while the push to talk keys are down, by the thread that watches them. """
		self.ctrl_held = threading.Event()
		""" Set by that thread once Ctrl is held with them: what they hold is then typed, and not said to her. """
		self.dictation = Dictation()
		""" What the press being held typed, touched only by the microphone thread. """
		self.handled = threading.Event()
		""" Cleared as the push to talk keys go down, and set again once the microphone thread handled what they held. """
		self.handled.set()
		self.awake_until = 0.0
		self.asking = False
		""" Set from the Qt thread while a permission request waits: a bare yes or no then answers it. """
		self.questions = False
		""" Set with `asking` when the request is Claude's questions: every sentence then goes to her face as a reply. """
		self.request: list[str] = []
		""" Sentences of the request being dictated. Both are touched only by the microphone thread. """
		self.phrases: dict[str, re.Pattern[str]] = {}
		""" The phrase of each action by its name, given by the process holding the actions: a request that is one is sent at once. """
		self.whisper_lock = threading.Lock()
		""" Held by the thread Whisper transcribes a sentence on, which the microphone thread waits for `TRANSCRIBING_S` at most. """
		self.corrector = Corrector()

	def run(self, frames: Iterator[Audio]) -> None:
		if self.config.correct_messages or self.config.correct_dictation:
			self.corrector.start()
		whisper = load_whisper()
		frames = spot_wake(
			self.held_apart(frames, whisper), self.on_spotted, self.config.wake_keywords, self.ears_broken.emit,
			self.config.name, self.config.wake_variants,
		)
		self.loaded.set()
		for speech in utterances(frames, self.config.pause_s):
			if speech is None:
				self.send()
				continue
			if not self.transcribes(speech):
				continue
			started = time.monotonic()
			# Waiting behind a sentence Whisper is stuck on would keep the push to talk keys from being read
			if self.whisper_lock.locked() or (said := self.transcribed(whisper, speech.audio)) is None:
				LOG.warning("Whisper is still busy, %.1f s of sound dropped", len(speech.audio) / RATE)
				continue
			text, language, probability = said
			# Without its text: most of what the microphone hears is not said to her, and the log is kept for weeks
			LOG.info(
				"Transcribed %.1f s of %s (%.2f) in %.2f s, %s",
				len(speech.audio) / RATE, language, probability, time.monotonic() - started,
				"ended" if speech.ended else "ongoing",
			)
			self.hear(text, language, ended=speech.ended)

	def press(self) -> None:
		""" The push to talk keys went down, or Ctrl joined them, told by the thread that watches them
		before the microphone thread sees it. """
		self.handled.clear()
		(self.typing if self.ctrl_held.is_set() else self.held).emit()

	def wait_for_user(self) -> None:
		""" Returns once the user is not talking to her: the push to talk keys up, and what they held handled. """
		waited = False
		while self.holding.is_set() or not self.handled.is_set():
			if not waited:
				LOG.info("Her voice waits for the push to talk keys")
				waited = True
			if self.holding.is_set():
				time.sleep(POLL_S)
			elif not self.handled.wait(HANDLING_S) and not self.holding.is_set():
				LOG.warning("What the push to talk keys held is still not handled %.0f s after their release", HANDLING_S)
				return

	def held_apart(self, frames: Iterator[Audio], whisper: Whisper) -> Iterator[Audio]:
		""" Passes the sound on, except while the push to talk keys are down: that sound is one request, sent on their release.

		Without the wake phrase, nothing else passes: the sound between two presses is dropped before anything listens to it.
		"""
		kept: list[Audio] = []
		for frame in frames:
			if self.holding.is_set():
				self.handled.clear()
				if not kept:
					self.request = []
					self.dictation = self.new_dictation()
				kept.append(frame)
				if self.ctrl_held.is_set():
					self.type_along(kept, whisper)
				continue
			if kept:
				self.say_held(kept, whisper)
				kept = []
			self.handled.set()
			if self.config.wake_phrase or not self.config.push_to_talk:
				yield frame

	def type_along(self, spoken: list[Audio], whisper: Whisper) -> None:
		""" Types as a dictation goes, transcribing it again and again without ever keeping the microphone waiting. """
		live = self.dictation
		if live.pending:
			if not live.pending.done():
				return
			live.take(live.pending.result()[0])
		if len(spoken) - live.sent < LIVE_FRAMES:
			return

		live.sent = len(spoken)
		# Searched in the recent sound only, as the keys may be held long in silence before a word
		talking = has_voice(spoken[-2 * LIVE_FRAMES:])
		live.voiced = live.voiced or talking
		if not live.voiced:
			return
		# Whisper hears a phrase faster and drops less of it than the whole dictation, so a pause of a second ends one
		live.closes_at = None if talking else len(spoken)
		live.pending = self.transcribing(whisper, np.concatenate(spoken[live.start:]), DICTATION_PROMPT)

	def say_held(self, spoken: list[Audio], whisper: Whisper) -> None:
		""" Sends what was said while the keys were held or answers her permission request, cancelling when no voice was held.
		With Ctrl held too, types what is not typed yet.
		"""
		started = time.monotonic()
		held_s = len(spoken) * FRAME / RATE
		LOG.info("Released the keys after %.1f s, transcribing", held_s)
		# Read before Whisper, as the next press clears it
		dictating = self.ctrl_held.is_set()
		if not dictating:
			self.released.emit()

		live = self.dictation
		if dictating and live.pending and live.closes_at is not None:
			# The phrase a pause ended is typed before the one the release ends
			wait([live.pending], TRANSCRIBING_S)
			if live.pending.done():
				live.take(live.pending.result()[0])
		heard = spoken[live.start:] if dictating else spoken
		spelled = DICTATION_PROMPT if dictating else ""
		said = self.transcribed(whisper, np.concatenate(heard), spelled) if has_voice(heard) else ("", "", 0.0)
		if said is None:
			LOG.warning("Whisper did not transcribe the %.1f s held within %.0f s, dropped", held_s, TRANSCRIBING_S)
			self.unheard.emit()
			return

		text, language, _ = said
		LOG.info("Held the keys %.1f s, handled in %.2f s", held_s, time.monotonic() - started)
		i18n.heard = language
		if dictating:
			self.dictation.finish(text)
		elif not text.strip():
			self.cancelled.emit()
		elif not (self.asking and self.answer(text.strip())):
			self.heard.emit(self.corrected(text.strip()))

	def transcribed(self, whisper: Whisper, audio: Audio, spelled: str = "") -> tuple[str, str, float] | None:
		""" What `transcribing` gives, or None when it did not end within `TRANSCRIBING_S`.

		The thread goes on until Whisper ends, as it cannot be stopped, and what it then gives is dropped.
		"""
		said = self.transcribing(whisper, audio, spelled)
		try:
			return said.result(TRANSCRIBING_S)
		except TimeoutError:
			said.cancel()
			return None

	def transcribing(self, whisper: Whisper, audio: Audio, spelled: str = "") -> Future[tuple[str, str, float]]:
		""" `transcribe` started on a thread of its own, one sentence at a time, Whisper told `spelled` before it,
		or how her name is spelled. """
		said: Future[tuple[str, str, float]] = Future()
		language = self.config.language
		spelled = whisper_prompt(
			spelled or spelling(self.config.name), tuple(self.config.glossary),
			lambda text: len(whisper.hf_tokenizer.encode(text).ids),
		)

		def run() -> None:
			with self.whisper_lock:
				if not said.set_running_or_notify_cancel():
					return
				try:
					said.set_result(transcribe(whisper, audio, language, spelled))
				except Exception as error:
					said.set_exception(error)

		threading.Thread(target=run, name="whisper", daemon=True).start()
		return said

	def hear(self, text: str, language: str, *, ended: bool) -> None:
		""" Acts on a sentence Whisper heard in `language`, which her lines then follow when the sentence was meant for her. """
		if not (text := self.after_transcribe(text, language)):
			return
		if self.asking and ended and self.answer(text):
			i18n.heard = language
			return

		match = self.config.wake.match(text)
		if match:
			i18n.heard = language
			self.wake()

		command = match.group(1) if match else text
		if ended and command and (self.request or time.monotonic() < self.awake_until):
			LOG.info("Said to her: %s", command)
			i18n.heard = language
			for part in SENTENCES.split(command):
				self.add(part)
			self.awake_until = 0.0

	@stp.hook
	def after_transcribe(self, text: str, language: str) -> str:
		""" Called on the microphone's thread with each sentence Whisper heard, which it gives back, changed, or empty to drop it. """
		return text

	def cancel(self) -> None:
		""" Drops the request being dictated and the wake that opened the window for one, from the Qt thread. """
		self.request = []
		self.awake_until = 0.0

	def wake(self) -> None:
		""" She is called, by the wake phrase Whisper heard or the one `spot_wake` caught in the sound before Whisper had it. """
		if time.monotonic() > self.awake_until:
			LOG.info("Woken")
			self.woke.emit()
		self.awake_until = time.monotonic() + FOLLOW_UP_S

	def on_spotted(self) -> None:
		""" Wakes her when the spotter is the gate, and otherwise logs when it would have, to measure it against Whisper. """
		if self.gated():
			self.wake()
		else:
			LOG.info("Wake phrase spotted")

	def gated(self) -> bool:
		return not GPU or self.config.wake_gate

	def transcribes(self, speech: Speech) -> bool:
		""" Whether Whisper hears the sentence: any without the gate, only the ended ones that start while she listens with it. """
		if not self.gated():
			return True
		started = time.monotonic() - len(speech.audio) / RATE
		return speech.ended and (self.asking or bool(self.request) or started < self.awake_until)

	def answer(self, text: str) -> bool:
		""" Gives her face the sentence as the answer to the permission request she asks about, and tells whether it is one:
		any sentence for Claude's questions, else a bare yes or no. """
		if self.questions:
			self.replied.emit(text)
		elif self.config.allow.fullmatch(text) or self.config.deny.fullmatch(text):
			self.answered.emit(bool(self.config.allow.fullmatch(text)))
		else:
			return False
		return True

	def add(self, sentence: str) -> None:
		self.request.append(sentence)
		request = " ".join(self.request)
		if self.config.cancel_alone.fullmatch(sentence) or self.config.cancel.search(request):
			self.request = []
			self.cancelled.emit()
		elif (action := match_phrase(self.phrases, sentence)) and action[0] == "stop_all":
			self.request = [sentence]
			self.send()
		elif self.config.done_alone.fullmatch(sentence):
			self.request.pop()
			self.send()
		elif self.config.done.search(request):
			self.request = [self.config.done.sub("", request)]
			self.send()
		elif match_phrase(self.phrases, request):
			self.send()
		else:
			self.dictated.emit(request)

	def send(self) -> None:
		request = " ".join(self.request)
		self.request = []
		if request:
			self.heard.emit(self.corrected(request))

	def corrected(self, request: str) -> str:
		""" The request with the words Whisper misheard corrected when the config asks for it, waiting for Haiku up to 3 s. """
		return self.corrector(request, self.config.glossary) if self.config.correct_messages else request

	def new_dictation(self) -> Dictation:
		""" A dictation for the press that starts, whose sentences are corrected before they are typed when the config asks for it. """
		if not self.config.correct_dictation:
			return Dictation()
		glossary = self.config.glossary
		return Dictation(lambda text: self.corrector(text, glossary, sent=False))


# Functions
def transcribe(whisper: Whisper, audio: Audio, language: str | None, spelled: str = SPELLING) -> tuple[str, str, float]:
	""" The text, the language Whisper detected or was given, and how sure it is of it, Whisper told `spelled` before it. """
	segments, info = whisper.transcribe(
		audio, language=language, beam_size=1, condition_on_previous_text=False, initial_prompt=spelled,
	)
	text = " ".join(segment.text.strip() for segment in segments)
	return ("" if is_echo(text, spelled) else text), info.language, info.language_probability


def is_echo(text: str, spelled: str = SPELLING) -> bool:
	""" Whether the text is `spelled` written back, whole or its last sentence, whatever its case and punctuation.

	>>> is_echo("Hey Claire, question."), is_echo("hey claire question"), is_echo("Hey Claire, question: il pleut ?")
	(True, True, False)
	>>> is_echo("Hey Claire, question.", "Grafana, Helm. Hey Claire, question."), is_echo("Grafana", "Grafana. Hey Claire, question.")
	(True, False)
	"""
	said = WORDS.findall(text.casefold())
	return said in (WORDS.findall(spelled.casefold()), WORDS.findall(spelled.rpartition(". ")[2].casefold()))

