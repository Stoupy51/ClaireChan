""" A meeting transcribed until it is stopped: the PC's speakers and the microphones, each on its own thread, into one text file.
Only a stop ends it: what fails is tried again, and `STATE` lets the next app go on with it after a restart or a crash.
Once it stops, if the config asks, the voices of the PC's sound are told apart into a second file that names them,
the first one kept as it was. """
# Imports
import contextlib
import functools
import itertools
import json
import logging
import os
import threading
import time
from collections import Counter
from collections.abc import Iterator
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

import numpy as np
import stouputils as stp
from PySide6.QtCore import QStandardPaths

from clairechan.config import Config
from clairechan.i18n import tr
from clairechan.paths import APP_DATA
from clairechan.voice.audio import MEETING_PAUSE, RATE, STALL_S, Audio, load_whisper, named_device, recorded, sound_device, utterances
from clairechan.voice.diarization import DiarizationError, speaker_of, speaker_turns, stop_running


# Classes
@dataclass(frozen=True)
class Line:
	""" A sentence of the transcription, and where it lies in the recording of its speakers, None for a microphone's. """
	said: datetime
	who: str
	text: str
	language: str
	recording: int | None
	start: float
	end: float

	def written(self, who: str) -> str:
		return f"[{self.said:%H:%M:%S}] {who}{tr(': ', ' : ')}{self.text}\n"


class Sound:
	""" A device's frames until the transcription stops, counted, kept in `kept` when its voices are to be told apart. """

	def __init__(self, frames: Iterator[Audio], kept: list[Kept] | None, running: threading.Event) -> None:
		self.heard = 0
		self.kept = kept
		self.frames = self.counted(itertools.takewhile(lambda _: running.is_set(), frames))

	def counted(self, frames: Iterator[Audio]) -> Iterator[Audio]:
		for frame in frames:
			self.heard += len(frame)
			if self.kept is not None:
				self.kept.append(frame.astype(np.float16))
			# The sign of life `resume` reads, never writing the file again once a stop removed it
			if self.heard % (ALIVE_S * RATE) < len(frame):
				with contextlib.suppress(OSError):
					os.utime(STATE)
			yield frame


class Meeting:
	""" The transcription in progress, if any. Its file gets one line per sentence, with the time and who said it. """

	def __init__(self) -> None:
		self.path = Path()
		self.running = threading.Event()
		self.writing = threading.Lock()
		self.lines: list[Line] = []
		self.recordings: list[list[Kept]] = []
		""" What each of the PC's speakers played, kept until its voices are told apart. """
		self.threads: list[threading.Thread] = []
		self.naming = threading.Thread()

	def start_as_configured(self) -> str:
		""" Starts transcribing the devices the config names, read again so that an edit applies without a restart. """
		try:
			config = Config.load()
		# Whatever the user wrote there: a broken table, a regex that does not compile, a word where a list goes
		except Exception as error:  # noqa: BLE001
			return tr(
				f"I can't read the config to know what to record: {type(error).__name__}: {error}",
				f"Je n'arrive pas à lire la config pour savoir quoi enregistrer : {type(error).__name__} : {error}",
			)
		return self.start(
			microphones=config.meeting_microphones, speakers=config.meeting_speakers, diarization=config.meeting_diarization,
		)

	def start(self, *, microphones: tuple[str, ...], speakers: tuple[str, ...], diarization: bool = False) -> str:
		""" Starts transcribing the devices named by part of their name, Windows' default microphone and speakers when none is.
		With `diarization`, the speakers' sound is kept to name its voices in a copy once the transcription stops. """
		if self.running.is_set():
			return tr(f"I'm already transcribing into {self.path.name}.", f"Je transcris déjà dans {self.path.name}.")
		for _, name, playing in sources(microphones, speakers):
			if isinstance(device := named_device(name, speakers=playing), str):
				return device

		folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)) / "Transcriptions"
		folder.mkdir(parents=True, exist_ok=True)
		path = folder / f"{tr('Meeting', 'Réunion')}_{datetime.now():%Y-%m-%d_%H-%M}.txt"
		self.record(path, microphones=microphones, speakers=speakers, diarization=diarization)
		return tr(
			f"Transcribing the PC's sound and your microphone into {self.path}.",
			f"Je transcris le son du PC et ton micro dans {self.path}.",
		)

	def resume(self, ready: threading.Event) -> None:
		""" Once `ready`, goes on with the transcription a restart or a crash cut, into its file, unless it gave no sign of life
		for `FRESH_S`, past which the user does not expect to be recorded. The PC's voices are not told apart then,
		as the sound heard before is lost. """
		ready.wait()
		if self.running.is_set() or not STATE.exists():
			return
		if time.time() - STATE.stat().st_mtime > FRESH_S:
			STATE.unlink()
			return

		state = json.loads(STATE.read_text(encoding="utf-8"))
		path = Path(state["path"])
		LOG.warning("Going on with the transcription %s", path.name)
		with path.open("a", encoding="utf-8") as file:
			note = tr("Transcription resumed after ClaireChan restarted", "Transcription reprise après un redémarrage de ClaireChan")
			file.write(f"[{datetime.now():%H:%M:%S}] {note}\n")
		self.record(path, microphones=tuple(state["microphones"]), speakers=tuple(state["speakers"]), diarization=False)

	def record(self, path: Path, *, microphones: tuple[str, ...], speakers: tuple[str, ...], diarization: bool) -> None:
		""" Starts a thread per device, writing into `path`, and keeps in `STATE` what `resume` needs. """
		stp.json_dump({"path": str(path), "microphones": microphones, "speakers": speakers}, STATE)
		self.path = path
		self.lines, self.recordings, self.threads = [], [], []
		# Each meeting stops on its own event: a stopped one's threads, still on a sentence, never see the next one start
		self.running = threading.Event()
		self.running.set()
		for who, name, playing in sources(microphones, speakers):
			kept: tuple[int, list[Kept]] | None = None
			if playing and diarization:
				kept = (len(self.recordings), [])
				self.recordings.append(kept[1])
			frames = recorded(functools.partial(sound_device, name, speakers=playing))
			arguments = (who, frames, kept, self.lines, self.path, self.running)
			self.threads.append(threading.Thread(target=self.transcribe, args=arguments, daemon=True))
		for thread in self.threads:
			thread.start()

	def stop(self) -> str:
		STATE.unlink(missing_ok=True)
		if not self.running.is_set():
			return tr("I'm not transcribing anything right now.", "Je ne transcris rien en ce moment.")
		self.running.clear()
		# Whether the PC spoke is known once the threads end, the last sentence of each still being transcribed
		naming = bool(self.recordings)
		if naming:
			arguments = (self.threads, self.lines, self.recordings, self.path)
			self.naming = threading.Thread(target=name_speakers, args=arguments, daemon=True)
			self.naming.start()
			self.recordings = []
		if not self.path.exists():
			return tr("I heard nothing.", "Je n'ai rien entendu.")
		if naming:
			return tr(
				f"Transcription saved in {self.path}. If the PC spoke, an experimental copy naming its speakers follows.",
				f"Transcription enregistrée dans {self.path}. Si le PC a parlé, une copie expérimentale nomme ses voix ensuite.",
			)
		return tr(f"Transcription saved in {self.path}.", f"Transcription enregistrée dans {self.path}.")

	def close(self) -> None:
		""" Stops the programs still telling voices apart, for any meeting, and says so when the last one's copy is lost. """
		if self.naming.is_alive():
			LOG.warning("The app quits before the speakers of %s are told apart: no copy naming them is written", self.path.name)
		stop_running()

	def transcribe(
		self, who: str, frames: Iterator[Audio], kept: tuple[int, list[Kept]] | None, lines: list[Line], path: Path,
		running: threading.Event,
	) -> None:
		""" Writes the device's sentences, keeping its sound in `kept` with the number of its recording, if given. """
		recording, sound = (kept[0], Sound(frames, kept[1], running)) if kept else (None, Sound(frames, None, running))
		while running.is_set():
			# What fails loses the sentence in hand, never the transcription: a GPU out of memory, a file another program holds
			try:
				# Loaded before any sound is read, as none is recorded while it loads
				load_whisper()
				# Sentences end on their own, so the pauses `utterances` reports mean nothing here
				for speech in utterances(sound.frames, pause_s=60.0, end_silence=MEETING_PAUSE):
					if speech and speech.ended:
						end = sound.heard / RATE
						start = end - len(speech.audio) / RATE
						said = Line(datetime.now(), who, text="", language="", recording=recording, start=start, end=end)
						self.write(speech.audio, said, lines, path)
				return
			except Exception:
				LOG.exception("A sentence of %s is lost, the transcription goes on", path.name)
				time.sleep(STALL_S)

	def write(self, audio: Audio, line: Line, lines: list[Line], path: Path) -> None:
		""" Adds to the file what Whisper hears in the sentence, if anything, `line` holding the rest about it. """
		whisper = load_whisper()
		_, _, likely = whisper.detect_language(audio)
		spoken = Counter(other.language for other in lines[-RECENT_LINES:])
		language, _ = max(likely, key=lambda guess: guess[1] * (1 + spoken[guess[0]]))

		segments, _ = whisper.transcribe(audio, language=language, beam_size=1, condition_on_previous_text=False)
		if text := " ".join(segment.text.strip() for segment in segments):
			line = replace(line, said=datetime.now(), text=text, language=language)
			with self.writing, path.open("a", encoding="utf-8") as file:
				lines.append(line)
				file.write(line.written(line.who))


# Functions
def name_speakers(threads: list[threading.Thread], lines: list[Line], recordings: list[list[Kept]], path: Path) -> None:
	""" Once the transcription's threads end, or the ones a device sending no sound keeps blocked have been waited for `JOIN_S`,
	writes a copy of its file with a name for each voice its speakers played, when they played any line. """
	for thread in threads:
		thread.join(timeout=JOIN_S)
		if thread.is_alive():
			LOG.warning(
				"A thread of %s still waits for sound after %s s: its speakers are told apart from what it wrote", path.name, JOIN_S,
			)
	if not any(line.recording is not None for line in lines):
		return
	try:
		said_by = speakers_of_lines(lines, recordings)
		if said_by:
			named = "".join(line.written(said_by.get(index, line.who)) for index, line in enumerate(lines))
			speakers_path(path).write_text(named, encoding="utf-8")
	except (DiarizationError, OSError) as error:
		LOG.warning("The speakers of %s could not be told apart: %s", path.name, error)
	except Exception:
		LOG.exception("The speakers of %s could not be told apart", path.name)


def speakers_of_lines(lines: list[Line], recordings: list[list[Kept]]) -> dict[int, str]:
	""" The name of the speaker of each line of the PC by its index, the voices of each recording told apart, which frees it. """
	names: dict[tuple[int, int], str] = {}
	said_by: dict[int, str] = {}
	for number, frames in enumerate(recordings):
		if not frames:
			continue
		turns = speaker_turns(joined(frames))
		for index, line in enumerate(lines):
			if line.recording == number and (speaker := speaker_of(line.start, line.end, turns)) is not None:
				count = len(names) + 1
				said_by[index] = names.setdefault((number, speaker), tr(f"Person {count}", f"Personne {count}"))
	return said_by


def joined(frames: list[Kept]) -> Audio:
	""" The frames in one single precision array, each freed once copied, so the sound is never held twice in full.

	>>> frames = [np.full(2, number, dtype=np.float16) for number in (1, 2)]
	>>> joined(frames).tolist(), frames
	([1.0, 1.0, 2.0, 2.0], [])
	"""
	audio: Audio = np.empty(sum(len(frame) for frame in frames), dtype=np.float32)
	frames.reverse()
	start = 0
	while frames:
		frame = frames.pop()
		audio[start:start + len(frame)] = frame
		start += len(frame)
	return audio


def speakers_path(path: Path) -> Path:
	""" Where the copy naming the speakers goes, beside the transcription. """
	return path.with_stem(f"{path.stem}_{tr('speakers', 'interlocuteurs')}")


def sources(microphones: tuple[str, ...], speakers: tuple[str, ...]) -> list[tuple[str, str, bool]]:
	""" Who the lines of each device are from, the part of its name the config gives, empty for Windows' default one,
	and whether it plays. """
	return [
		(f"{who} ({name})" if len(names) > 1 else who, name, playing)
		for who, names, playing in ((tr("Me", "Moi"), microphones, False), ("PC", speakers, True))
		for name in names or ("",)
	]


# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
STATE: Path = APP_DATA / "meeting.json"
""" The transcription in progress, from its start to the stop that removes it, its modification time the last sign of life. """
ALIVE_S: int = 30
FRESH_S: float = 600.0
JOIN_S: float = 60.0
""" How long a transcription's thread is waited for once it is stopped: it ends with the next sound its device sends,
which a PC that plays nothing does not send. """
RECENT_LINES: int = 20
""" Lines whose languages outweigh Whisper's doubts on a short word, few enough for a meeting to change language. """
type Kept = np.ndarray[tuple[int], np.dtype[np.float16]]
""" A frame kept until the voices are told apart, in half precision: an hour of sound takes 115 MB. """
MEETING: Meeting = Meeting()
""" The one meeting transcription, started and stopped by voice, which a reload keeps as long as this line does not change. """

