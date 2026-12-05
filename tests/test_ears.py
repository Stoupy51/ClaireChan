""" Her ears as the config sets them: Whisper's model, and the pronunciations the wake spotter listens for. """
# Imports
import struct
from pathlib import Path
from typing import ClassVar

import numpy as np
import pytest

import clairechan.config
from clairechan.voice import audio, wake
from clairechan.voice.wake import PRONUNCIATIONS, WORD_START

# Constants
VOCABULARY: tuple[str, ...] = tuple(sorted({token for pronunciation in PRONUNCIATIONS for token in pronunciation.split()}))
""" The tokens of the default pronunciations, the vocabulary of the stand-in for the spotter's model. """


# Classes
class Spotter:
	""" Stands in for sherpa-onnx's spotter, keeping the keywords file it was given. """
	made: ClassVar[list[str]] = []

	def __init__(self, **files: object) -> None:
		Spotter.made.append(Path(str(files["keywords_file"])).read_text(encoding="utf-8"))

	def create_stream(self) -> Spotter:
		return self

	def accept_waveform(self, _rate: int, _frame: object) -> None:
		return None

	def is_ready(self, _stream: object) -> bool:
		return False


# Functions
@pytest.fixture
def spotter(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
	""" The spotter's model in the test's folder, with the default pronunciations' tokens, and the keywords files it is made with. """
	monkeypatch.setattr(wake, "MODEL", tmp_path / "wake")
	(tmp_path / "wake").mkdir()
	for name in wake.FILES:
		(tmp_path / "wake" / name).write_text("", encoding="utf-8")
	lines = (f"{token.replace('_', WORD_START)} {index}" for index, token in enumerate(VOCABULARY))
	(tmp_path / "wake" / "tokens.txt").write_text("\n".join(lines), encoding="utf-8")
	monkeypatch.setattr(wake.sherpa_onnx, "KeywordSpotter", Spotter)
	Spotter.made = []
	return Spotter.made


def test_whisper_runs_the_model_the_config_names(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	made: list[tuple[str, str, str]] = []

	def whisper(model: str, *, device: str, compute_type: str) -> None:
		made.append((model, device, compute_type))

	config = tmp_path / "config.toml"
	config.write_text('whisper_model = "medium"\n', encoding="utf-8")
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", config)
	monkeypatch.setattr(audio, "Whisper", whisper)
	monkeypatch.setattr(audio, "GPU", False)
	audio.load_whisper.cache_clear()
	try:
		audio.load_whisper()
	finally:
		audio.load_whisper.cache_clear()
	assert made == [("medium", "cpu", "int8")]


def test_the_spotter_listens_for_hey_claire_unless_the_config_gives_keywords(spotter: list[str]) -> None:
	assert wake.load_spotter()[1] == []
	assert wake.load_spotter(("_HE Y _C LA IR",))[1] == []
	assert spotter[0].replace(WORD_START, "_").splitlines() == list(PRONUNCIATIONS)
	assert spotter[1] == f"{WORD_START}HE Y {WORD_START}C LA IR"


def test_a_keyword_of_a_token_the_model_lacks_is_left_out_and_told(spotter: list[str]) -> None:
	told: list[list[str]] = []
	frames = wake.spot_wake(iter([np.zeros(10, np.float32)]), lambda: None, ("_HE Y _BOB", "_HE Y _C LA IR"), told.append)
	next(frames, None)
	assert told == [['The wake keyword "_HE Y _BOB" is left out: the spotter has no token _BOB']]
	assert spotter == [f"{WORD_START}HE Y {WORD_START}C LA IR"]


def piece(token: str, score: float = -5.0) -> bytes:
	""" A piece of a SentencePiece model, as a `ModelProto` message holds it. """
	text = token.replace("_", WORD_START).encode()
	message = b"\x0a" + bytes([len(text)]) + text + b"\x15" + struct.pack("<f", score)
	return b"\x0a" + bytes([len(message)]) + message


def test_a_character_of_another_name_is_spotted_by_the_tokens_of_her_name(spotter: list[str], tmp_path: Path) -> None:
	(tmp_path / "wake" / wake.BPE).write_bytes(b"".join(piece(token) for token in VOCABULARY))
	assert wake.load_spotter((), "Ayla", "aïla")[1] == []
	assert spotter[0].replace(WORD_START, "_").splitlines() == [
		"_HE Y _A Y LA", "_HE Y _A I LA", "_HE _A Y LA", "_HE _A I LA",
	]
	assert wake.load_spotter((), "claire")[1] == []
	assert spotter[1].replace(WORD_START, "_").splitlines() == list(PRONUNCIATIONS)


def test_no_keyword_left_brings_hey_claire_back(spotter: list[str]) -> None:
	_, problems = wake.load_spotter(("_BOB",))
	assert len(problems) == 2
	assert "listens for \"Hey Claire\"" in problems[1]
	assert spotter[0].replace(WORD_START, "_").splitlines() == list(PRONUNCIATIONS)

