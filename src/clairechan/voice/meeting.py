""" A meeting transcribed until it is stopped: the PC's speakers and the microphones, each on its own thread, into one text file. """
# Imports
import itertools
import re
import threading
from collections.abc import Iterator
from datetime import datetime
from pathlib import Path

import soundcard as sc
from PySide6.QtCore import QStandardPaths

from clairechan.i18n import tr
from clairechan.voice.audio import Audio, device_names, load_whisper, recorded, sound_device, utterances


# Classes
class Meeting:
	""" The transcription in progress, if any. Its file gets one line per sentence, with the time and who said it. """

	def __init__(self) -> None:
		self.path = Path()
		self.running = threading.Event()
		self.writing = threading.Lock()
		self.threads: list[threading.Thread] = []

	def start(self, *, microphones: tuple[str, ...], speakers: tuple[str, ...]) -> str:
		""" Starts transcribing the devices named by part of their name, Windows' default microphone and speakers when none is. """
		if self.running.is_set():
			return tr(f"I'm already transcribing into {self.path.name}.", f"Je transcris déjà dans {self.path.name}.")
		devices: list[tuple[str, sc.Microphone]] = []
		for who, names, playing in ((tr("Me", "Moi"), microphones, False), ("PC", speakers, True)):
			for name in names or ("",):
				device = named_device(name, speakers=playing)
				if isinstance(device, str):
					return device
				devices.append((f"{who} ({name})" if len(names) > 1 else who, device))

		folder = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.DocumentsLocation)) / "Transcriptions"
		folder.mkdir(parents=True, exist_ok=True)
		self.path = folder / f"{tr('Meeting', 'Réunion')}_{datetime.now():%Y-%m-%d_%H-%M}.txt"
		# Each meeting stops on its own event: a stopped one's threads, still on a sentence, never see the next one start
		self.running = threading.Event()
		self.running.set()
		self.threads = [
			threading.Thread(target=self.transcribe, args=(who, recorded(device), self.path, self.running), daemon=True)
			for who, device in devices
		]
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
		if not self.path.exists():
			return tr("I heard nothing.", "Je n'ai rien entendu.")
		return tr(f"Transcription saved in {self.path}.", f"Transcription enregistrée dans {self.path}.")

	def transcribe(self, speaker: str, frames: Iterator[Audio], path: Path, running: threading.Event) -> None:
		whisper = load_whisper()
		# Sentences end on their own, so the pauses `utterances` reports mean nothing here
		for speech in utterances(itertools.takewhile(lambda _: running.is_set(), frames), pause_s=60.0):
			if speech is None or not speech.ended:
				continue

			segments, _ = whisper.transcribe(speech.audio, beam_size=1, condition_on_previous_text=False)
			text = " ".join(segment.text.strip() for segment in segments)
			if not text:
				continue
			with self.writing, path.open("a", encoding="utf-8") as file:
				file.write(f"[{datetime.now():%H:%M:%S}] {speaker}{tr(': ', ' : ')}{text}\n")


# Functions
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
MEETING: Meeting = Meeting()
""" The one meeting transcription, started and stopped by voice, which a reload keeps as long as this line does not change. """

