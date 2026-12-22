""" A spoken request kept open across pauses until its closing words or a long silence. """
# Imports
import ctypes
import threading
import time
from array import array
from collections.abc import Callable, Iterator
from dataclasses import replace
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest
from listening import listener, voiced

from clairechan import i18n
from clairechan.i18n import tr
from clairechan.voice import audio as audio_module, dictation as dictation_module, listener as listener_module
from clairechan.voice.audio import FRAME, RATE, Audio, Speech
from clairechan.voice.dictation import KEYEVENTF_KEYUP, Input
from clairechan.voice.listener import SPELLING, transcribe


# Functions
def test_a_request_ends_only_on_its_last_words(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.add("Écris un script qui range mes captures.")
	voice.add("C'est tout, et trie-les par date.")
	assert sent == []

	voice.add("Envoie.")
	assert sent == ["Écris un script qui range mes captures. C'est tout, et trie-les par date"]


def test_a_short_word_ends_a_request_only_as_a_sentence_of_its_own(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.add("Résume le document jusqu'à la fin.")
	assert sent == []

	voice.add("Fin.")
	assert sent == ["Résume le document jusqu'à la fin."]


@pytest.mark.parametrize(("said", "request_sent"), [
	("Hé Claire, qu'est-ce qu'il y a sur mon écran ? Terminé.", "qu'est-ce qu'il y a sur mon écran ?"),
	("Hé Claire, mets une tête spéciale aux zombies. Merci, terminé.", "mets une tête spéciale aux zombies. Merci"),
], ids=["after-punctuation", "after-comma"])
def test_a_word_after_the_punctuation_of_a_single_utterance_ends_the_request(
	said: str, request_sent: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.hear(said, "fr", ended=True)
	assert sent == [request_sent]


def test_a_bare_yes_or_no_answers_a_permission_request_only_while_she_asks(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	answers: list[bool] = []
	voice.answered.connect(answers.append)
	voice.hear("Oui.", "fr", ended=True)
	assert answers == []

	voice.asking = True
	voice.hear("Oui.", "fr", ended=True)
	voice.hear("Non !", "fr", ended=True)
	voice.hear("Peut-être plus tard.", "fr", ended=True)
	assert answers == [True, False]
	assert sent == []


def test_every_sentence_said_while_she_asks_claudes_questions_goes_to_her_face(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	replies: list[str] = []
	voice.replied.connect(replies.append)
	voice.asking = voice.questions = True
	voice.hear("Autre.", "fr", ended=True)
	voice.hear("Un bleu un peu plus clair.", "fr", ended=True)
	assert replies == ["Autre.", "Un bleu un peu plus clair."]
	assert sent == []


def test_a_request_is_sent_after_a_pause_or_dropped(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.add("Ouvre Spotify.")
	voice.send()
	voice.add("Supprime le dossier.")
	voice.add("Annule !")
	assert sent == ["Ouvre Spotify.", "<cancelled>"]


def test_her_lines_follow_the_language_of_what_is_said_to_her_only(monkeypatch: pytest.MonkeyPatch) -> None:
	voice = listener([], monkeypatch)
	voice.hear("Hé Claire, quel temps fait-il ?", "fr", ended=True)
	voice.hear("Thank you.", "en", ended=True)
	assert tr("Yes?", "Oui ?") == "Oui ?"

	voice.hear("Hey Claire, set a timer for 5 minutes.", "en", ended=True)
	assert i18n.heard == "en"


def test_on_the_cpu_whisper_hears_only_the_sentences_she_listens_to(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(listener_module, "GPU", False)
	voice = listener([], monkeypatch)
	sentence = np.zeros(2 * RATE, np.float32)
	assert not voice.transcribes(Speech(audio=sentence, ended=True))

	voice.wake()
	assert voice.transcribes(Speech(audio=sentence, ended=True))
	assert not voice.transcribes(Speech(audio=sentence, ended=False))


def test_closing_the_bubble_drops_the_request_and_the_wake(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.wake()
	voice.add("Ouvre Spotify.")
	voice.cancel()
	voice.hear("Et ouvre Discord.", "fr", ended=True)
	voice.send()
	assert sent == []


def test_a_stop_said_as_a_sentence_of_its_own_replaces_the_request_being_dictated(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.add("Écris un script qui range mes captures.")
	voice.add("Annule tout.")
	assert sent == ["Annule tout."]
	assert voice.request == []

	voice.add("Ouvre Spotify et arrête tout ce bruit.")
	assert sent == ["Annule tout."]


def test_the_sentence_given_to_whisper_as_context_is_dropped_when_it_writes_it_back() -> None:
	whisper = Mock()

	def written(text: str) -> str:
		whisper.transcribe.return_value = [SimpleNamespace(text=f" {text}")], SimpleNamespace(language="en", language_probability=0.5)
		return transcribe(whisper, np.zeros(RATE, np.float32), None)[0]

	assert written(SPELLING) == ""
	assert written("Hey Claire question") == ""
	assert written("Hey Claire, question: il pleut ?") == "Hey Claire, question: il pleut ?"
	# A name of the list said in a dictation is enough for Whisper to go on with the rest of it
	assert written("Prends Opus, Sonnet, Haiku, Claire. Puis relance.") == "Prends Opus. Puis relance."
	assert written("Sonnet, Haiku, Claire.") == ""


def test_the_sound_said_while_the_keys_are_held_is_one_request_sent_on_their_release(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	frame: Audio = np.zeros(160, np.float32)

	def transcribe(whisper: object, audio: Audio, language: str | None, _spelled: str = "") -> tuple[str, str, float]:
		return f"{len(audio)} samples", "fr", 1.0

	def frames() -> Iterator[Audio]:
		yield frame
		voice.holding.set()
		yield frame
		yield frame
		voice.holding.clear()
		yield frame

	monkeypatch.setattr(listener_module, "transcribe", transcribe)
	monkeypatch.setattr(listener_module, "has_voice", voiced)
	passed = list(voice.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	assert sent == ["320 samples"]
	assert len(passed) == 2


def test_with_the_wake_phrase_off_only_the_held_keys_speak_to_her_and_a_held_yes_answers_a_permission(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.config = replace(voice.config, wake_phrase=False, push_to_talk=(124,))
	answers: list[bool] = []
	voice.answered.connect(answers.append)
	voice.asking = True
	frame: Audio = np.zeros(160, np.float32)

	def oui(whisper: object, audio: Audio, language: str | None, _spelled: str = "") -> tuple[str, str, float]:
		return "oui", "fr", 1.0

	def frames() -> Iterator[Audio]:
		yield frame
		voice.holding.set()
		yield frame
		voice.holding.clear()
		yield frame

	monkeypatch.setattr(listener_module, "transcribe", oui)
	monkeypatch.setattr(listener_module, "has_voice", voiced)
	assert list(voice.held_apart(frames(), whisper=None)) == []  # pyright: ignore[reportArgumentType]
	assert answers == [True] and sent == []


def test_releasing_the_keys_ends_listening_even_when_whisper_is_stuck_and_says_it_dropped_what_they_held(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	told: list[str] = []
	voice.released.connect(lambda: told.append("released"))
	voice.unheard.connect(lambda: told.append("unheard"))
	frame: Audio = np.zeros(160, np.float32)
	gpu_freed = threading.Event()

	def stuck(*arguments: object) -> tuple[str, str, float]:
		gpu_freed.wait()
		return "trop tard", "fr", 1.0

	def frames() -> Iterator[Audio]:
		voice.holding.set()
		yield frame
		voice.holding.clear()
		yield frame

	monkeypatch.setattr(listener_module, "TRANSCRIBING_S", 0.05)
	monkeypatch.setattr(listener_module, "transcribe", stuck)
	monkeypatch.setattr(listener_module, "has_voice", voiced)
	started = time.monotonic()
	list(voice.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	gpu_freed.set()
	assert time.monotonic() - started < 1.0
	assert told == ["released", "unheard"] and sent == []
	assert voice.handled.is_set()


def test_a_dictation_is_typed_as_it_is_spoken_with_ctrl_lifted_and_never_said_to_her(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.asking = True
	told: list[str] = []
	voice.answered.connect(lambda: told.append("answered"))
	voice.released.connect(lambda: told.append("released"))
	voice.cancelled.connect(lambda: told.append("cancelled"))
	# Whisper's successive hearings of a growing sound, the last one of the whole of it
	hearings = iter([
		" Oui, ça.", " Oui, ça a été", " Oui, ça a été drôle à", " Oui, ça a été drôle à Noël", " Oui, ça a été drôle à Noël 🎄 ",
	])
	frame: Audio = np.zeros(160, np.float32)
	right_ctrl = 0xA3
	typed: list[str] = []
	typed_while_held: list[str] = []

	def send_input(count: int, events: ctypes.Array[Input], size: int) -> int:
		assert size == 40, "SendInput refuses any size but that of INPUT"
		lift, *characters, put_back = events[:count]
		assert (lift.ki.wVk, put_back.ki.wVk) == (right_ctrl, right_ctrl), "Ctrl must be lifted around the characters"
		assert lift.ki.dwFlags & KEYEVENTF_KEYUP and not put_back.ki.dwFlags & KEYEVENTF_KEYUP
		units = array("H", [event.ki.wScan for event in characters if not event.ki.dwFlags & KEYEVENTF_KEYUP])
		typed.append(units.tobytes().decode("utf-16-le"))
		return count

	def key_state(key: int) -> int:
		return 0x8000 if key == right_ctrl else 0

	def transcribe(whisper: object, audio: Audio, language: str | None, _spelled: str = "") -> tuple[str, str, float]:
		return next(hearings), "fr", 1.0

	def frames() -> Iterator[Audio]:
		voice.holding.set()
		voice.ctrl_held.set()
		for _ in range(4):
			yield frame
			if voice.dictation.pending:
				voice.dictation.pending.result(5)
		typed_while_held.extend(typed)
		voice.holding.clear()
		yield frame

	monkeypatch.setattr(ctypes.windll.user32, "SendInput", send_input)
	monkeypatch.setattr(ctypes.windll.user32, "GetAsyncKeyState", key_state)
	monkeypatch.setattr(listener_module, "transcribe", transcribe)
	monkeypatch.setattr(listener_module, "has_voice", voiced)
	monkeypatch.setattr(dictation_module, "has_voice", voiced)
	monkeypatch.setattr(dictation_module, "ends_silent", Mock(return_value=False))
	monkeypatch.setattr(dictation_module, "LIVE_FRAMES", 1)
	list(voice.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	# Two hearings agree on the first words, which are typed before the keys are released, the rest once they are
	assert typed_while_held == ["Oui, ", "ça a "]
	assert typed[len(typed_while_held):] == ["été drôle à Noël 🎄 "]
	assert told == [] and sent == []


SPEECH: Audio = np.ones(FRAME, np.float32)
MURMUR: Audio = np.full(FRAME, 0.4, np.float32)
""" Neither a voice nor a silence, as words said too briefly are. """
SILENCE: Audio = np.zeros(FRAME, np.float32)


def dictate(sound: list[Audio], hearing: Callable[[Audio], str], monkeypatch: pytest.MonkeyPatch) -> str:
	""" What a dictation types when its keys are held for `sound`, each frame filled with its chance of being a voice. """
	voice = listener([], monkeypatch)
	typed: list[str] = []

	def transcribe(whisper: object, audio: Audio, language: str | None, _spelled: str = "") -> tuple[str, str, float]:
		return hearing(audio), "fr", 1.0

	def frames() -> Iterator[Audio]:
		voice.holding.set()
		voice.ctrl_held.set()
		for frame in sound:
			yield frame
			if voice.dictation.pending:
				voice.dictation.pending.result(5)
		voice.holding.clear()
		yield SILENCE

	def chance(audio: Audio) -> Audio:
		return audio[-1:]

	monkeypatch.setattr(audio_module, "get_vad_model", lambda: chance)
	monkeypatch.setattr(listener_module, "transcribe", transcribe)
	monkeypatch.setattr(dictation_module, "type_text", typed.append)
	list(voice.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	return "".join(typed)


def test_the_end_of_a_dictation_is_typed_when_whisper_rewrites_its_start_with_fewer_words(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	hearings = iter(["Il faut que je range dans mes dossiers"] * 3 + ["Il faut qu'on range dans mes dossiers"])
	typed = dictate([SPEECH] * 48, lambda _audio: next(hearings), monkeypatch)
	assert typed == "Il faut que je range dans mes dossiers "


def test_a_dictated_phrase_ends_on_a_silence_and_never_on_words_said_too_briefly(monkeypatch: pytest.MonkeyPatch) -> None:
	heard_frames: list[int] = []

	def hearing(audio: Audio) -> str:
		heard_frames.append(len(audio) // FRAME)
		return ""

	dictate([SPEECH] * 16 + [MURMUR] * 32 + [SILENCE] * 16 + [SPEECH] * 16, hearing, monkeypatch)
	assert heard_frames == [16, 32, 48, 64, 16, 16]


def test_keys_held_without_a_voice_send_nothing_and_never_wake_whisper(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	frame: Audio = np.zeros(160, np.float32)

	def frames() -> Iterator[Audio]:
		voice.holding.set()
		yield frame
		voice.holding.clear()
		yield frame

	def never(*arguments: object) -> tuple[str, str, float]:
		raise AssertionError("Whisper heard a silence")

	def silent(frames: list[Audio]) -> bool:
		return False

	monkeypatch.setattr(listener_module, "transcribe", never)
	monkeypatch.setattr(listener_module, "has_voice", silent)
	list(voice.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	assert sent == ["<cancelled>"]

