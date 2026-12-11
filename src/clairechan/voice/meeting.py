""" A meeting transcribed until it is stopped: the PC's speakers and the microphones, each on its own thread, into one text file.
Once it stops, if the config asks, the voices of the PC's sound are told apart into a second file that names them,
the first one kept as it was. """
# Imports
import itertools
import logging
import re
import threading
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import numpy as np
import soundcard as sc
from PySide6.QtCore import QStandardPaths

from clairechan.config import Config
from clairechan.i18n import tr
from clairechan.voice.audio import RATE, Audio, load_whisper, recorded, sound_device, utterances
from clairechan.voice.devices import device_names
from clairechan.voice.diarization import DiarizationError, speaker_of, speaker_turns, stop_running


# Classes
@dataclass(frozen=True)
class Line:
	""" A sentence of the transcription, and where it lies in the recording of its speakers, None for a microphone's. """
	said: datetime
	who: str
	text: str
	recording: int | None
	start: float
	end: float

	def written(self, who: str) -> str:
		return f"[{self.said:%H:%M:%S}] {who}{tr(': ', ' : ')}{self.text}\n"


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
		devices = named_devices(microphones, speakers)
		if isinstance(devices, str):
			return devices

		folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)) / "Transcriptions"
		folder.mkdir(parents=True, exist_ok=True)
		self.path = folder / f"{tr('Meeting', 'Réunion')}_{datetime.now():%Y-%m-%d_%H-%M}.txt"
		self.lines, self.recordings, self.threads = [], [], []
		# Each meeting stops on its own event: a stopped one's threads, still on a sentence, never see the next one start
		self.running = threading.Event()
		self.running.set()
		for who, device, playing in devices:
			kept: tuple[int, list[Kept]] | None = None
			if playing and diarization:
				kept = (len(self.recordings), [])
				self.recordings.append(kept[1])
			arguments = (who, recorded(device), kept, self.lines, self.path, self.running)
			self.threads.append(threading.Thread(target=self.transcribe, args=arguments, daemon=True))
		for thread in self.threads:
			thread.start()
		return tr(
			f"Transcribing the PC's sound and your microphone into {self.path}.",
			f"Je transcris le son du PC et ton micro dans {self.path}.",
		)

	def stop(self) -> str:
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
		whisper = load_whisper()
		recording = kept[0] if kept else None
		heard = 0

		def counted(frames: Iterator[Audio]) -> Iterator[Audio]:
			nonlocal heard
			for frame in frames:
				heard += len(frame)
				if kept:
					kept[1].append(frame.astype(np.float16))
				yield frame

		# Sentences end on their own, so the pauses `utterances` reports mean nothing here
		for speech in utterances(counted(itertools.takewhile(lambda _: running.is_set(), frames)), pause_s=60.0):
			if speech is None or not speech.ended:
				continue

			segments, _ = whisper.transcribe(speech.audio, beam_size=1, condition_on_previous_text=False)
			text = " ".join(segment.text.strip() for segment in segments)
			if not text:
				continue
			line = Line(
				said=datetime.now(), who=who, text=text, recording=recording,
				start=(heard - len(speech.audio)) / RATE, end=heard / RATE,
			)
			with self.writing, path.open("a", encoding="utf-8") as file:
				lines.append(line)
				file.write(line.written(who))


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


def named_devices(microphones: tuple[str, ...], speakers: tuple[str, ...]) -> list[tuple[str, sc.Microphone, bool]] | str:
	""" Each device named by part of its name, Windows' default ones when none is, with who its lines are from and whether it plays.
	What she says instead when a name matches none, or several and none in full. """
	devices: list[tuple[str, sc.Microphone, bool]] = []
	for who, names, playing in ((tr("Me", "Moi"), microphones, False), ("PC", speakers, True)):
		for name in names or ("",):
			device = named_device(name, speakers=playing)
			if isinstance(device, str):
				return device
			devices.append((f"{who} ({name})" if len(names) > 1 else who, device, playing))
	return devices


def named_device(name: str, *, speakers: bool) -> sc.Microphone | str:
	""" The device a name of the config stands for, or what she says when it matches none, or several and none in full. """
	names = device_names(speakers=speakers) if name else []
	matches = [full for full in names if name in full]
	if len(matches) > 1 and name not in names:
		listed = ", ".join(matches)
		return tr(
			f'Several devices match "{name}": {listed}. Give a longer part of the name in the config.',
			f"Plusieurs périphériques correspondent à « {name} » : {listed}. Donne un morceau de nom plus long dans la config.",
		)

	try:
		return sound_device(name, speakers=speakers)
	# soundcard last tries the name as a pattern of its letters, which a lone parenthesis breaks
	except (IndexError, re.error):
		return unknown_device(name, speakers=speakers)


def unknown_device(name: str, *, speakers: bool) -> str:
	""" What she says when no device matches a name of the config, with the names Windows gives them. """
	names = ", ".join(device_names(speakers=speakers))
	if speakers:
		return tr(
			f'No speakers match "{name}". Windows has: {names}.',
			f"Aucun haut-parleur ne correspond à « {name} ». Windows a : {names}.",
		)
	return tr(
		f'No microphone matches "{name}". Windows has: {names}.',
		f"Aucun micro ne correspond à « {name} ». Windows a : {names}.",
	)


# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
JOIN_S: float = 60.0
""" How long a transcription's thread is waited for once it is stopped: it ends with the next sound its device sends,
which a PC that plays nothing does not send. """
type Kept = np.ndarray[tuple[int], np.dtype[np.float16]]
""" A frame kept until the voices are told apart, in half precision: an hour of sound takes 115 MB. """
MEETING: Meeting = Meeting()
""" The one meeting transcription, started and stopped by voice, which a reload keeps as long as this line does not change. """

