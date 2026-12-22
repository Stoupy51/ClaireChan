""" The glossary: Whisper told the user's words, and Haiku correcting those it misheard before a request is sent
or a dictation typed, each by its own switch. """
# Imports
import dataclasses
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from waiting import WAIT_S

import clairechan.config
from clairechan.config import DEFAULTS, Config
from clairechan.voice import correction, dictation
from clairechan.voice.correction import PROMPT_TOKENS, whisper_prompt
from clairechan.voice.listener import Listener

# Constants
FAKE_CORRECTOR: Path = Path(__file__).with_name("fake_corrector.py")


# Functions
@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Listener, list[str]]]:
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	monkeypatch.setattr(correction.stream, "helper", lambda _prompt: [sys.executable, str(FAKE_CORRECTOR)])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	monkeypatch.setattr(correction, "CORRECTION_S", WAIT_S)
	config = dataclasses.replace(Config.load(), correct_messages=True, glossary={"Kubernetes": ("Cubernetis",)})
	listener = Listener(config)
	sent: list[str] = []
	listener.heard.connect(sent.append)
	yield listener, sent
	listener.corrector.close()


@pytest.mark.parametrize(("said", "corrected", "misheard"), [
	("Demande à Cubernetis de relire la PR.", "Demande à Kubernetes de relire la PR.", "Demande à Cubernetis de relire la PR."),
	("Quelle heure est-il ?", "Quelle heure est-il ?", ""),
], ids=["misheard", "nothing-misheard"])
def test_a_misheard_word_is_corrected_before_the_request_is_sent(
	heard: tuple[Listener, list[str]], said: str, corrected: str, misheard: str,
) -> None:
	listener, sent = heard
	listener.add(said)
	listener.send()
	assert sent == [corrected]
	assert listener.corrector.heard_as(corrected) == misheard


@pytest.mark.parametrize("request_text", ["Cubernetis crash maintenant.", "Cubernetis slow maintenant."])
def test_a_failed_or_late_correction_sends_what_whisper_heard(
	heard: tuple[Listener, list[str]], request_text: str, monkeypatch: pytest.MonkeyPatch,
) -> None:
	listener, sent = heard
	listener.add(request_text)
	with monkeypatch.context() as patch:
		patch.setattr(correction, "CORRECTION_S", 0.5)
		listener.send()
	listener.add("Cubernetis encore.")
	listener.send()
	assert sent == [request_text, "Kubernetes encore."]


def test_a_closed_corrector_leaves_its_process_waited_for_and_its_pipes_closed(heard: tuple[Listener, list[str]]) -> None:
	corrector = heard[0].corrector
	corrector.start()
	process = corrector.process
	corrector.close()
	assert process
	assert process.returncode is not None
	assert process.stdin
	assert process.stdout
	assert process.stdin.closed
	assert process.stdout.closed


def test_the_requests_are_sent_as_heard_without_their_switch_even_with_the_dictation_one(
	heard: tuple[Listener, list[str]],
) -> None:
	listener, sent = heard
	listener.config = dataclasses.replace(listener.config, correct_messages=False, correct_dictation=True)
	listener.add("Demande à Cubernetis.")
	listener.send()
	assert sent == ["Demande à Cubernetis."]


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> list[str]:
	""" What the dictation types into the focused window, in order. """
	keys: list[str] = []
	monkeypatch.setattr(dictation, "type_text", keys.append)
	return keys


def test_a_corrected_dictation_types_each_sentence_once_ended_then_the_rest_on_release(
	heard: tuple[Listener, list[str]], typed: list[str],
) -> None:
	listener, sent = heard
	listener.config = dataclasses.replace(listener.config, correct_messages=False, correct_dictation=True)
	spoken = listener.new_dictation()
	spoken.hear("Ouvre Cubernetis puis")
	spoken.hear("Ouvre Cubernetis puis ferme")
	assert not spoken.typed, "a sentence Whisper did not end yet waits"
	spoken.hear("Ouvre Cubernetis. Puis ferme")
	spoken.hear("Ouvre Cubernetis. Puis ferme le")
	assert spoken.typed == ["Ouvre", "Cubernetis."]
	spoken.finish("Ouvre Cubernetis. Puis ferme Cubernetis.")
	assert typed == ["Ouvre Kubernetes. ", "Puis ferme Kubernetes. "]
	assert sent == []
	# A dictation goes to another window, never into the conversation's messages
	assert not listener.corrector.recent
	assert not listener.corrector.misheard


def test_the_dictation_is_typed_word_by_word_as_heard_without_its_switch_even_with_the_messages_one(
	heard: tuple[Listener, list[str]], typed: list[str],
) -> None:
	listener, _ = heard
	spoken = listener.new_dictation()
	spoken.hear("Ouvre Cubernetis puis")
	spoken.hear("Ouvre Cubernetis puis ferme")
	assert typed == ["Ouvre Cubernetis "]
	spoken.end("Ouvre Cubernetis puis ferme.")
	assert typed == ["Ouvre Cubernetis ", "puis ferme. "]


def test_a_failed_correction_types_the_dictation_as_heard(heard: tuple[Listener, list[str]], typed: list[str]) -> None:
	listener, _ = heard
	listener.config = dataclasses.replace(listener.config, correct_dictation=True)
	spoken = listener.new_dictation()
	spoken.finish("Cubernetis crash maintenant.")
	assert typed == ["Cubernetis crash maintenant. "]


def test_the_glossary_given_to_whisper_stays_within_what_it_keeps() -> None:
	def letters(text: str) -> int:
		return len(text)

	terms = tuple(f"Term{index}" for index in range(200))
	prompt = whisper_prompt("Hey Claire, question.", terms, letters)
	assert letters(f" {prompt}") <= PROMPT_TOKENS
	assert prompt.startswith("Term0, Term1,")
	assert prompt.endswith(". Hey Claire, question.")

