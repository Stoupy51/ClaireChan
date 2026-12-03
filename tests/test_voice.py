""" A spoken request kept open across pauses until its closing words or a long silence. """
# Imports
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

import clairechan.config
from clairechan import i18n
from clairechan.actions import PHRASES
from clairechan.config import DEFAULTS, Config, save_setting
from clairechan.i18n import tr
from clairechan.voice import listener as listener_module, speech as speech_module
from clairechan.voice.audio import RATE, Audio, Speech
from clairechan.voice.listener import SPELLING, Listener, transcribe
from clairechan.voice.speech import Voice


# Functions
def listener(sent: list[str], monkeypatch: pytest.MonkeyPatch) -> Listener:
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	voice = Listener(Config.load())
	voice.phrases = PHRASES
	voice.heard.connect(sent.append)
	voice.cancelled.connect(lambda: sent.append("<cancelled>"))
	return voice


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


def test_a_word_after_the_punctuation_of_a_single_utterance_ends_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.hear("Hé Claire, qu'est-ce qu'il y a sur mon écran ? Terminé.", "fr", ended=True)
	assert sent == ["qu'est-ce qu'il y a sur mon écran ?"]


def test_a_short_word_after_a_comma_ends_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.hear("Hé Claire, mets une tête spéciale aux zombies. Merci, terminé.", "fr", ended=True)
	assert sent == ["mets une tête spéciale aux zombies. Merci"]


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


def test_the_sentence_given_to_whisper_as_context_is_dropped_when_it_writes_it_back_on_silence() -> None:
	whisper = Mock()

	def written(text: str) -> str:
		whisper.transcribe.return_value = [SimpleNamespace(text=f" {text}")], SimpleNamespace(language="en", language_probability=0.5)
		return transcribe(whisper, np.zeros(RATE, np.float32), None)[0]

	assert written(SPELLING) == ""
	assert written("Hey Claire question") == ""
	assert written("Hey Claire, question: il pleut ?") == "Hey Claire, question: il pleut ?"


def test_the_volume_is_set_in_the_config_whether_or_not_the_file_has_the_key(tmp_path: Path) -> None:
	config = tmp_path / "config.toml"
	config.write_text('cancel = "stop"\n', encoding="utf-8")
	save_setting("volume", "0.50", config)
	save_setting("volume", "0.25", config)
	assert config.read_text(encoding="utf-8") == 'cancel = "stop"\n\nvolume = 0.25\n'


def oui(whisper: object, audio: Audio, language: str | None) -> tuple[str, str, float]:
	return "oui", "fr", 1.0


def voiced(frames: list[Audio]) -> bool:
	return True


def silent(frames: list[Audio]) -> bool:
	return False


def test_the_sound_said_while_the_keys_are_held_is_one_request_sent_on_their_release(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	frame: Audio = np.zeros(160, np.float32)

	def transcribe(whisper: object, audio: Audio, language: str | None) -> tuple[str, str, float]:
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

	monkeypatch.setattr(listener_module, "transcribe", never)
	monkeypatch.setattr(listener_module, "has_voice", silent)
	list(voice.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	assert sent == ["<cancelled>"]


class Process:
	""" A process of her voice, the engine or the translator, that only records being killed. """

	def __init__(self) -> None:
		self.killed = False

	def kill(self) -> None:
		self.killed = True


def test_her_voice_switched_off_hushes_her_and_stops_its_processes() -> None:
	voice = Voice(None, 1.0)
	engine, translator = Process(), Process()
	voice.engine, voice.translator = engine, translator  # pyright: ignore[reportAttributeAccessIssue]
	voice.on = True
	voice.switch(on=False, style=1)
	assert (engine.killed, translator.killed) == (True, True)
	assert (voice.engine, voice.translator) == (None, None)


def test_an_engine_still_starting_when_her_voice_is_switched_off_is_stopped(monkeypatch: pytest.MonkeyPatch) -> None:
	voice = Voice(None, 1.0)
	voice.on = True
	engine = Process()

	def start() -> Process:
		voice.switch(on=False, style=1)
		return engine

	monkeypatch.setattr(speech_module, "engine_answers", lambda: False)
	monkeypatch.setattr(speech_module, "start_engine", start)
	voice.ensure_engine()
	assert engine.killed
	assert voice.engine is None


def test_her_lines_are_dropped_while_her_voice_is_off(monkeypatch: pytest.MonkeyPatch) -> None:
	voice = Voice(None, 1.0)
	queued: list[object] = []
	monkeypatch.setattr(voice.lines, "put", queued.append)
	voice.say("Hello.", 1)
	voice.on = True
	voice.say("Hello again.", 1)
	assert queued == [("Hello again.", 1)]


def test_her_voice_switched_on_again_readies_the_engine_with_her_style(monkeypatch: pytest.MonkeyPatch) -> None:
	readied: list[int] = []
	done = threading.Event()

	def ready(_voice: Voice, style: int) -> None:
		readied.append(style)
		done.set()

	monkeypatch.setattr(Voice, "ready_engine", ready)
	voice = Voice(None, 1.0)
	voice.switch(on=True, style=7)
	voice.switch(on=True, style=7)
	assert done.wait(timeout=5)
	assert readied == [7]

