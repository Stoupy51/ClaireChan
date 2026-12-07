""" The glossary: Whisper told the user's words, and Haiku correcting those it misheard before a request is sent. """
# Imports
import dataclasses
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

import clairechan.config
from clairechan.config import DEFAULTS, Config
from clairechan.voice import correction
from clairechan.voice.correction import PROMPT_TOKENS, whisper_prompt
from clairechan.voice.listener import Listener

# Constants
FAKE_CORRECTOR: Path = Path(__file__).with_name("fake_corrector.py")


# Functions
@pytest.fixture
def heard(monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[Listener, list[str]]]:
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	monkeypatch.setattr(correction.stream, "helper", lambda _prompt: [sys.executable, str(FAKE_CORRECTOR)])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	monkeypatch.setattr(correction, "CORRECTION_S", 2.0)
	config = dataclasses.replace(Config.load(), correct_transcripts=True, glossary={"Kubernetes": ("Cubernetis",)})
	listener = Listener(config)
	sent: list[str] = []
	listener.heard.connect(sent.append)
	yield listener, sent
	listener.corrector.close()


def test_a_misheard_word_is_corrected_before_the_request_is_sent(heard: tuple[Listener, list[str]]) -> None:
	listener, sent = heard
	listener.add("Demande à Cubernetis de relire la PR.")
	listener.send()
	assert sent == ["Demande à Kubernetes de relire la PR."]
	assert listener.corrector.heard_as("Demande à Kubernetes de relire la PR.") == "Demande à Cubernetis de relire la PR."


def test_a_request_with_nothing_misheard_is_sent_as_it_is(heard: tuple[Listener, list[str]]) -> None:
	listener, sent = heard
	listener.add("Quelle heure est-il ?")
	listener.send()
	assert sent == ["Quelle heure est-il ?"]
	assert listener.corrector.heard_as("Quelle heure est-il ?") == ""


@pytest.mark.parametrize("request_text", ["Cubernetis crash maintenant.", "Cubernetis slow maintenant."])
def test_a_failed_or_late_correction_sends_what_whisper_heard(heard: tuple[Listener, list[str]], request_text: str) -> None:
	listener, sent = heard
	listener.add(request_text)
	listener.send()
	listener.add("Cubernetis encore.")
	listener.send()
	assert sent == [request_text, "Kubernetes encore."]


def test_the_requests_are_sent_as_heard_without_the_setting(heard: tuple[Listener, list[str]]) -> None:
	listener, sent = heard
	listener.config = dataclasses.replace(listener.config, correct_transcripts=False)
	listener.add("Demande à Cubernetis.")
	listener.send()
	assert sent == ["Demande à Cubernetis."]


def test_the_glossary_given_to_whisper_stays_within_what_it_keeps() -> None:
	def letters(text: str) -> int:
		return len(text)

	terms = tuple(f"Term{index}" for index in range(200))
	prompt = whisper_prompt("Hey Claire, question.", terms, letters)
	assert letters(f" {prompt}") <= PROMPT_TOKENS
	assert prompt.startswith("Term0, Term1,")
	assert prompt.endswith(". Hey Claire, question.")

