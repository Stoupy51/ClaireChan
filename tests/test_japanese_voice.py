""" Her Japanese voice: the translator and the engine her PC says her lines with. """
# Imports
import json
import sys
import urllib.parse
from pathlib import Path

import pytest
from fake_engine import FakeEngine

from clairechan.voice import japanese
from clairechan.voice.engines import aivisspeech
from clairechan.voice.japanese import Translator

# Constants
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_claude.py")


# Functions
def test_a_line_said_twice_is_sent_once_to_the_translator_wrapped_in_a_tag(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	seen = tmp_path / "seen.jsonl"
	monkeypatch.setattr(japanese.stream, "helper", lambda _prompt: [sys.executable, str(FAKE_CLAUDE), str(seen)])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	translator = Translator(env=None)
	try:
		assert translator("こんにちは") == "Done: <line>こんにちは</line>"
		assert translator("こんにちは") == "Done: <line>こんにちは</line>"
	finally:
		translator.close()
	sent = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
	assert sent == [{"type": "user", "message": {"role": "user", "content": "<line>こんにちは</line>"}}]


def test_an_answer_without_kana_is_asked_once_more_of_a_fresh_conversation(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	seen = tmp_path / "seen.jsonl"
	starts: list[str] = []

	def helper(prompt: str) -> list[str]:
		starts.append(prompt)
		return [sys.executable, str(FAKE_CLAUDE), str(seen)]

	monkeypatch.setattr(japanese.stream, "helper", helper)
	translator = Translator(env=None)
	try:
		translator.start()
		assert translator("Bonjour") == "Done: <line>Bonjour</line>"
	finally:
		translator.close()
	assert len(starts) == 2
	assert len(seen.read_text(encoding="utf-8").splitlines()) == 2
	assert "without kana, asked again in a fresh conversation: Done: <line>Bonjour</line>" in caplog.text


def test_japanese_quotation_marks_are_not_said() -> None:
	assert japanese.spoken("Bonjour", lambda _text: "「こんにちは」") == "こんにちは"
	assert japanese.spoken("「ありがとう」『はい』", lambda _text: "unused") == "ありがとうはい"


def test_a_closed_translator_leaves_its_process_waited_for_and_its_pipes_closed(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(japanese.stream, "helper", lambda _prompt: [sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")])  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	translator = Translator(env=None)
	translator.start()
	process = translator.process
	translator.close()
	assert process
	assert process.returncode is not None
	assert process.stdin
	assert process.stdout
	assert process.stdin.closed
	assert process.stdout.closed


def test_the_pc_synthesizes_a_sentence_at_its_own_rate_with_its_vowels(monkeypatch: pytest.MonkeyPatch) -> None:
	engine = FakeEngine()
	monkeypatch.setattr(aivisspeech, "ENGINE_API", engine)
	aivisspeech.synthesize.cache_clear()
	spoken = aivisspeech.AivisSpeech().synthesize("おはよう。", 7)
	assert [vowel for _at, vowel in spoken.vowels] == ["o", "a", ""]
	assert spoken.rate == aivisspeech.RATE
	assert len(spoken.sound) == aivisspeech.RATE
	paths = [path for path, _body in engine.requests]
	assert paths == [f"/audio_query?{urllib.parse.urlencode({'text': 'おはよう。', 'speaker': 7})}", "/synthesis?speaker=7"]

