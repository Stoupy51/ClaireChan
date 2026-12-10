""" NeMo-Speech.cpp: its download and the turns of speech it tells apart. """
# Imports
import hashlib
import io
import re
import subprocess
import urllib.error
import zipfile
from pathlib import Path

import numpy as np
import pytest
from fake_nemo import Program

from clairechan.voice import diarization
from clairechan.voice.audio import RATE
from clairechan.voice.diarization import Turn


# Classes
class Response(io.BytesIO):
	""" What urlopen gives, the bytes of a file. """


# Functions
def program_archive(*names: str) -> bytes:
	""" A release archive of NeMo-Speech.cpp holding the given files under its folder. """
	packed = io.BytesIO()
	with zipfile.ZipFile(packed, "w") as archive:
		for name in names:
			archive.writestr(f"nemo-speech-{diarization.VERSION}-windows-x86_64-cpu/{name}", name)
	return packed.getvalue()


@pytest.fixture
def program_folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" Where the program goes, in `tmp_path`. """
	monkeypatch.setattr(diarization, "FOLDER", tmp_path)
	monkeypatch.setattr(diarization, "PROGRAM", tmp_path / "nemo-speech" / "bin" / "nemo-speech.exe")
	monkeypatch.setattr(diarization, "MODELS", tmp_path / "models")
	return tmp_path


def test_the_program_is_unpacked_only_once_its_archive_is_checked_even_over_a_folder_left_without_it(
	program_folder: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	archive = program_archive("bin/nemo-speech.exe", "bin/ggml.dll", "share/nemo-speech/model-index.json", "../outside.txt")

	def urlopen(url: str, timeout: float) -> Response:
		return Response(archive)

	monkeypatch.setattr(diarization.urllib.request, "urlopen", urlopen)
	monkeypatch.setattr(diarization, "PROGRAM_SHA256", hashlib.sha256(b"another archive").hexdigest())
	with pytest.raises(diarization.DiarizationError, match="SHA-256"):
		diarization.install_program()
	assert not any(program_folder.iterdir())

	installed = program_folder / "nemo-speech"
	(installed / "bin").mkdir(parents=True)
	(installed / "bin" / "stale.dll").write_bytes(b"")
	monkeypatch.setattr(diarization, "PROGRAM_SHA256", hashlib.sha256(archive).hexdigest())
	diarization.install_program()
	assert sorted(path.name for path in program_folder.iterdir()) == ["nemo-speech"]
	assert sorted(path.relative_to(installed).as_posix() for path in installed.rglob("*") if path.is_file()) == [
		"bin/ggml.dll", "bin/nemo-speech.exe", "share/nemo-speech/model-index.json",
	]


def test_no_network_is_a_diarization_error(program_folder: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	def urlopen(url: str, timeout: float) -> Response:
		raise urllib.error.URLError("no route to host")

	monkeypatch.setattr(diarization.urllib.request, "urlopen", urlopen)
	with pytest.raises(diarization.DiarizationError, match="could not be downloaded"):
		diarization.install_program()


@pytest.fixture
def nemo_speech(program_folder: Path, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
	""" The program in place, its runs answered by `Program`. Gives the command of each run. """
	diarization.PROGRAM.parent.mkdir(parents=True)
	diarization.PROGRAM.write_bytes(b"")
	monkeypatch.setattr(Program, "runs", [])
	monkeypatch.setattr(Program, "failure", None)
	monkeypatch.setattr(diarization.subprocess, "Popen", Program)
	return Program.runs


def test_the_turns_are_read_from_the_program_and_a_voice_short_pauses_bridged(nemo_speech: list[list[str]]) -> None:
	turns = diarization.speaker_turns(np.zeros(2 * RATE, dtype=np.float32))
	assert turns == [Turn(0.0, 1.8, 0), Turn(1.0, 1.3, 1)]
	assert [command[2] for command in nemo_speech] == ["pull", "diarize"]
	assert not Path(nemo_speech[1][3]).parent.exists()
	assert not diarization.RUNNING


@pytest.mark.parametrize(("failure", "message"), [
	(subprocess.TimeoutExpired("nemo-speech", 61.0), "stopped after 61 s"),
	((3221225477, "loading model\nGGML_ASSERT failed\n"), "code 3221225477: GGML_ASSERT failed"),
])
def test_a_killed_or_failed_program_is_a_diarization_error(
	nemo_speech: list[list[str]], failure: subprocess.TimeoutExpired | tuple[int, str], message: str,
) -> None:
	Program.failure = failure
	with pytest.raises(diarization.DiarizationError, match=re.escape(message)):
		diarization.speaker_turns(np.zeros(2 * RATE, dtype=np.float32))
	assert not diarization.RUNNING


def test_a_missing_program_is_a_diarization_error(program_folder: Path) -> None:
	diarization.PROGRAM.mkdir(parents=True)
	with pytest.raises(diarization.DiarizationError, match="could not start"):
		diarization.run("pull", diarization.MODEL_NAME, limit=5.0)

