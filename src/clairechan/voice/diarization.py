""" Who speaks when in what the PC played during a meeting, by NVIDIA's Nemotron 3 Diarization (up to 8 voices),
run by NVIDIA's NeMo-Speech.cpp as a program of its own: a crash, a hang or a memory spike ends it, never the app.
Experimental: on real calls it is not measured yet, and a voice it hears too little is missed. """
# Imports
import hashlib
import io
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import soundfile as sf

from clairechan.config import APP_DATA
from clairechan.voice.audio import RATE, Audio

# Constants
VERSION: str = "0.3.1"
PROGRAM_URL: str = (
	f"https://github.com/NVIDIA/NeMo-Speech.cpp/releases/download/v{VERSION}/nemo-speech-{VERSION}-windows-x86_64-cpu.zip"
)
""" NeMo-Speech.cpp (Apache 2.0, with ggml under MIT and KenLM under LGPL 2.1), its CPU build for Windows: 8.3 MB. """
PROGRAM_SHA256: str = "18b422adc6866fcc0778c6505a5ea0bd5d4e10e4916cde6b8687b63ac25ae3c8"
MODEL_NAME: str = "nvidia/Nemotron-3-Diarization"
""" The weights (OpenMDW 1.1) in q8_0, 102 MB, which the program downloads at the revision and SHA-256 it pins. """
FOLDER: Path = APP_DATA / "diarization"
PROGRAM: Path = FOLDER / f"nemo-speech-{VERSION}" / "bin" / "nemo-speech.exe"
MODELS: Path = FOLDER / "models"
BRIDGE_S: float = 0.5
""" A voice's pauses shorter than this are spoken: chosen on half of the measured calls, it lowers their error on the other half. """
DIARIZE_OPTIONS: tuple[str, ...] = (
	"--preset", "v3-offline", "--pad-onset", "0", "--pad-offset", "0", "--min-duration-on", "0", "--min-duration-off", "0",
)
""" The model's 30 s chunks, ten times faster than its default streaming pass, and its turns as the model gives them.
The program's own padding and filled pauses tripled its false alarms on the measured calls: `BRIDGE_S` alone was chosen. """
DOWNLOAD_LIMIT_S: float = 1800.0
FLAGS: int = getattr(subprocess, "CREATE_NO_WINDOW", 0) | getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
RUNNING: set[subprocess.Popen[str]] = set()
""" The programs telling voices apart right now, killed if the app quits meanwhile. """


# Classes
@dataclass(frozen=True)
class Turn:
	start: float
	end: float
	speaker: int


class DiarizationError(Exception):
	""" Why the voices could not be told apart, in one line: the transcription stays as it is and no copy is written. """


# Functions
def speaker_turns(audio: Audio) -> list[Turn]:
	""" The turns of each speaker in 16 kHz audio, the program and the model downloaded on the first call (110 MB). """
	install_program()
	pull_model()
	with tempfile.TemporaryDirectory(prefix="clairechan-diarization-") as folder:
		wav, rttm = Path(folder) / "meeting.wav", Path(folder) / "meeting.rttm"
		with sf.SoundFile(wav, "w", RATE, 1) as file:
			file.write(audio)
		run("diarize", str(wav), "--model", MODEL_NAME, "--device", "cpu", *DIARIZE_OPTIONS, "--format", "rttm",
			"--output", str(rttm), limit=time_limit(len(audio) / RATE))
		if not rttm.exists():
			raise DiarizationError("NeMo-Speech.cpp wrote no speaker turns")
		return bridged(read_rttm(rttm.read_text(encoding="utf-8")), BRIDGE_S)


def time_limit(seconds: float) -> float:
	""" How long the program may take on a recording, about six times what it took on two cores: a hang ends without a copy.

	>>> time_limit(60.0), time_limit(3600.0)
	(90.0, 1860.0)
	"""
	return 60.0 + seconds / 2


def run(*arguments: str, limit: float) -> None:
	""" Runs NeMo-Speech.cpp below normal priority, `DiarizationError` when it fails, is stopped, or outlives its limit,
	being then killed. """
	environment = {**os.environ, "NEMO_SPEECH_MODEL_DIR": str(MODELS), "NO_COLOR": "1"}
	try:
		child = subprocess.Popen(
			[str(PROGRAM), "--quiet", *arguments], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True,
			encoding="utf-8", errors="replace", env=environment, creationflags=FLAGS,
		)
	except OSError as error:
		raise DiarizationError(f"NeMo-Speech.cpp could not start: {error}") from error
	RUNNING.add(child)
	try:
		_, errors = child.communicate(timeout=limit)
	except subprocess.TimeoutExpired as error:
		child.kill()
		child.communicate()
		raise DiarizationError(f"NeMo-Speech.cpp {arguments[0]} was stopped after {limit:.0f} s") from error
	finally:
		RUNNING.discard(child)
	if child.returncode != 0:
		last = (errors.strip().splitlines() or ["no message"])[-1]
		raise DiarizationError(f"NeMo-Speech.cpp {arguments[0]} failed with code {child.returncode}: {last}")


def stop_running() -> None:
	""" Kills the programs still running, as Windows lets a child outlive the app that started it. """
	for child in list(RUNNING):
		child.kill()


def pull_model() -> None:
	""" Has the program download the model, checked against the size and SHA-256 it pins, which it skips once done. """
	run("pull", MODEL_NAME, limit=DOWNLOAD_LIMIT_S)


def install_program() -> None:
	""" Downloads the program's archive, checks it, and unpacks it beside then into place, unless it is there. """
	if PROGRAM.exists():
		return
	if sys.platform != "win32" or platform.machine().lower() not in ("amd64", "x86_64"):
		raise DiarizationError("NeMo-Speech.cpp is set up here for Windows on x86-64 only")
	data = downloaded(PROGRAM_URL, PROGRAM_SHA256)
	installed = PROGRAM.parent.parent
	partial = installed.with_name(f"{installed.name}.part")
	shutil.rmtree(partial, ignore_errors=True)
	partial.mkdir(parents=True)
	unpack(data, partial)

	if not (partial / "bin" / PROGRAM.name).exists():
		raise DiarizationError(f"{PROGRAM_URL} holds no {PROGRAM.name}")
	# A folder left without its program, by an antivirus for one, would stop the move: Windows never moves a folder onto another
	shutil.rmtree(installed, ignore_errors=True)
	partial.replace(installed)


def unpack(archive_data: bytes, folder: Path) -> None:
	""" Writes the archive's files into the folder, without the folder they all lie in.
	Its `bin` holds the program and its libraries, its `share` the index of the models it may pull and the licences. """
	with zipfile.ZipFile(io.BytesIO(archive_data)) as archive:
		for member in archive.infolist():
			parts = Path(member.filename).parts[1:]
			if member.is_dir() or not parts or ".." in parts or Path(member.filename).is_absolute():
				continue
			target = folder.joinpath(*parts)
			target.parent.mkdir(parents=True, exist_ok=True)
			target.write_bytes(archive.read(member))


def downloaded(url: str, sha256: str) -> bytes:
	""" The file at the URL, `DiarizationError` when it cannot be fetched or is not the one whose SHA-256 is given. """
	try:
		with urllib.request.urlopen(url, timeout=60) as response:
			data: bytes = response.read()
	except OSError as error:
		raise DiarizationError(f"{url} could not be downloaded: {error}") from error
	if hashlib.sha256(data).hexdigest() != sha256:
		raise DiarizationError(f"{url} does not have the expected SHA-256")
	return data


def read_rttm(text: str) -> list[Turn]:
	""" The turns of an RTTM file, its speakers numbered from 0 in the order they first speak.

	>>> read_rttm("SPEAKER m 1 2.500 1.000 <NA> <NA> speaker_3 <NA> <NA>\\nSPEAKER m 1 0.000 2.000 <NA> <NA> speaker_1 <NA> <NA>\\n")
	[Turn(start=0.0, end=2.0, speaker=0), Turn(start=2.5, end=3.5, speaker=1)]
	"""
	rows = sorted(
		(float(parts[3]), float(parts[3]) + float(parts[4]), parts[7])
		for parts in (line.split() for line in text.splitlines())
		if len(parts) > 7 and parts[0] == "SPEAKER" and float(parts[4]) > 0
	)
	numbers: dict[str, int] = {}
	return [Turn(start, end, numbers.setdefault(label, len(numbers))) for start, end, label in rows]


def bridged(turns: Sequence[Turn], gap: float) -> list[Turn]:
	""" The turns with each voice's pauses shorter than `gap` filled, in order of start.

	>>> bridged([Turn(0.0, 1.0, 0), Turn(1.2, 2.0, 1), Turn(1.4, 3.0, 0), Turn(4.0, 5.0, 0)], 0.5)
	[Turn(start=0.0, end=3.0, speaker=0), Turn(start=1.2, end=2.0, speaker=1), Turn(start=4.0, end=5.0, speaker=0)]
	"""
	spans: dict[int, list[list[float]]] = {}
	for turn in sorted(turns, key=lambda turn: turn.start):
		spoken = spans.setdefault(turn.speaker, [])
		if spoken and turn.start - spoken[-1][1] < gap:
			spoken[-1][1] = max(spoken[-1][1], turn.end)
		else:
			spoken.append([turn.start, turn.end])
	return sorted(
		(Turn(start, end, speaker) for speaker, spoken in spans.items() for start, end in spoken), key=lambda turn: turn.start,
	)


def speaker_of(start: float, end: float, turns: Sequence[Turn]) -> int | None:
	""" The speaker who talks the longest between two times, None when nobody does.

	>>> turns = [Turn(0.0, 4.0, 0), Turn(4.0, 9.0, 1)]
	>>> speaker_of(3.0, 8.0, turns), speaker_of(0.5, 4.5, turns), speaker_of(10.0, 12.0, turns)
	(1, 0, None)
	"""
	spoken: dict[int, float] = {}
	for turn in turns:
		overlap = min(end, turn.end) - max(start, turn.start)
		if overlap > 0:
			spoken[turn.speaker] = spoken.get(turn.speaker, 0.0) + overlap
	return max(spoken, key=spoken.__getitem__) if spoken else None

