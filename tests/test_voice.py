""" A spoken request kept open across pauses until its closing words or a long silence. """
# Imports
import ctypes
import hashlib
import io
import itertools
import re
import subprocess
import threading
import time
import urllib.error
import zipfile
from array import array
from collections.abc import Callable, Iterator
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar, Self, override
from unittest.mock import Mock

import numpy as np
import pytest
import soundfile as sf

import clairechan.config
from clairechan import i18n
from clairechan.actions import PHRASES
from clairechan.config import DEFAULTS, Config, save_setting
from clairechan.i18n import tr
from clairechan.voice import audio, diarization, listener as listener_module, meeting, speech as speech_module
from clairechan.voice.audio import FRAME, RATE, Audio, Speech
from clairechan.voice.diarization import Turn
from clairechan.voice.dictation import KEYEVENTF_KEYUP, Input
from clairechan.voice.engines import Spoken, Synthesizer
from clairechan.voice.listener import SPELLING, Listener, transcribe
from clairechan.voice.meeting import Meeting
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


def test_every_sentence_said_while_she_asks_claudes_questions_goes_to_her_face(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	replies: list[str] = []
	voice.replied.connect(replies.append)
	voice.asking = voice.questions = True
	voice.hear("Autre.", "fr", ended=True)
	voice.hear("Un bleu un peu plus clair.", "fr", ended=True)
	assert replies == ["Autre.", "Un bleu un peu plus clair."]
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


def oui(whisper: object, audio: Audio, language: str | None, _spelled: str = "") -> tuple[str, str, float]:
	return "oui", "fr", 1.0


def voiced(frames: list[Audio]) -> bool:
	return True


def silent(frames: list[Audio]) -> bool:
	return False


def test_the_sound_said_while_the_keys_are_held_is_one_request_sent_on_their_release(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	frame: Audio = np.zeros(160, np.float32)

	def transcribe(whisper: object, audio: Audio, language: str | None, _spelled: str = "") -> tuple[str, str, float]:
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


def test_releasing_the_keys_ends_listening_even_when_whisper_is_stuck_and_says_it_dropped_what_they_held(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	told: list[str] = []
	voice.released.connect(lambda: told.append("released"))
	voice.unheard.connect(lambda: told.append("unheard"))
	frame: Audio = np.zeros(160, np.float32)
	gpu_freed = threading.Event()

	def stuck(*arguments: object) -> tuple[str, str, float]:
		gpu_freed.wait()
		return "trop tard", "fr", 1.0

	def frames() -> Iterator[Audio]:
		voice.holding.set()
		yield frame
		voice.holding.clear()
		yield frame

	monkeypatch.setattr(listener_module, "TRANSCRIBING_S", 0.05)
	monkeypatch.setattr(listener_module, "transcribe", stuck)
	monkeypatch.setattr(listener_module, "has_voice", voiced)
	started = time.monotonic()
	list(voice.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	gpu_freed.set()
	assert time.monotonic() - started < 1.0
	assert told == ["released", "unheard"] and sent == []
	assert voice.handled.is_set()


def test_a_dictation_is_typed_as_it_is_spoken_with_ctrl_lifted_and_never_said_to_her(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.asking = True
	told: list[str] = []
	voice.answered.connect(lambda: told.append("answered"))
	voice.released.connect(lambda: told.append("released"))
	voice.cancelled.connect(lambda: told.append("cancelled"))
	# Whisper's successive hearings of a growing sound, the last one of the whole of it
	hearings = iter([
		" Oui, ça.", " Oui, ça a été", " Oui, ça a été drôle à", " Oui, ça a été drôle à Noël", " Oui, ça a été drôle à Noël 🎄 ",
	])
	frame: Audio = np.zeros(160, np.float32)
	right_ctrl = 0xA3
	typed: list[str] = []
	typed_while_held: list[str] = []

	def send_input(count: int, events: ctypes.Array[Input], size: int) -> int:
		assert size == 40, "SendInput refuses any size but that of INPUT"
		lift, *characters, put_back = events[:count]
		assert (lift.ki.wVk, put_back.ki.wVk) == (right_ctrl, right_ctrl), "Ctrl must be lifted around the characters"
		assert lift.ki.dwFlags & KEYEVENTF_KEYUP and not put_back.ki.dwFlags & KEYEVENTF_KEYUP
		units = array("H", [event.ki.wScan for event in characters if not event.ki.dwFlags & KEYEVENTF_KEYUP])
		typed.append(units.tobytes().decode("utf-16-le"))
		return count

	def key_state(key: int) -> int:
		return 0x8000 if key == right_ctrl else 0

	def transcribe(whisper: object, audio: Audio, language: str | None, _spelled: str = "") -> tuple[str, str, float]:
		return next(hearings), "fr", 1.0

	def frames() -> Iterator[Audio]:
		voice.holding.set()
		voice.ctrl_held.set()
		for _ in range(4):
			yield frame
			if voice.dictation.pending:
				voice.dictation.pending.result(5)
		typed_while_held.extend(typed)
		voice.holding.clear()
		yield frame

	monkeypatch.setattr(ctypes.windll.user32, "SendInput", send_input)
	monkeypatch.setattr(ctypes.windll.user32, "GetAsyncKeyState", key_state)
	monkeypatch.setattr(listener_module, "transcribe", transcribe)
	monkeypatch.setattr(listener_module, "has_voice", voiced)
	monkeypatch.setattr(listener_module, "LIVE_FRAMES", 1)
	list(voice.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	# Two hearings agree on the first words, which are typed before the keys are released, the rest once they are
	assert typed_while_held == ["Oui, ", "ça a "]
	assert typed[len(typed_while_held):] == ["été drôle à Noël 🎄 "]
	assert told == [] and sent == []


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


class Device:
	""" A sound device as soundcard lists it. """

	def __init__(self, name: str) -> None:
		self.name = name
		self.id = f"{{id}}.{name}"


class SoundCard:
	""" The devices of a PC with two microphones and two outputs, the loopback of an output named as the output itself.

	A name matches as in soundcard: by id, then as a part of the name, then as a regex of its letters.
	"""
	microphones = (Device("Microphone (RODE NT-USB)"), Device("Microphone (Webcam)"))
	speakers = (Device("Sonar - Chat"), Device("Sonar - Media"))

	def default_microphone(self) -> Device:
		return self.microphones[1]

	def default_speaker(self) -> Device:
		return self.speakers[1]

	def get_speaker(self, name: str) -> Device:
		return self.match(name, self.speakers)

	def get_microphone(self, name: str, include_loopback: bool = False) -> Device:
		return self.match(name, (*self.microphones, *(self.speakers if include_loopback else ())))

	def match(self, name: str, devices: tuple[Device, ...]) -> Device:
		matching = [
			device for device in devices if name == device.id or name in device.name or re.match(".*".join(name), device.name)
		]
		if not matching:
			raise IndexError(name)
		return matching[0]

	def all_speakers(self) -> list[Device]:
		return list(self.speakers)

	def all_microphones(self) -> list[Device]:
		return list(self.microphones)


@pytest.fixture
def recording(monkeypatch: pytest.MonkeyPatch) -> list[str]:
	""" The names of the devices a meeting records, with the sound and Whisper left out. """
	recorded: list[str] = []

	def record(device: Device) -> Iterator[Audio]:
		recorded.append(device.name)
		return iter(())

	monkeypatch.setattr(audio, "sc", SoundCard())
	monkeypatch.setattr(meeting, "recorded", record)
	monkeypatch.setattr(meeting, "load_whisper", lambda: None)
	return recorded


def test_a_meeting_records_the_windows_defaults_or_the_devices_the_config_names(recording: list[str]) -> None:
	transcription = Meeting()
	transcription.start(microphones=(), speakers=())
	transcription.stop()
	transcription.start(microphones=("RODE",), speakers=("Chat", "Media"))
	transcription.stop()
	assert recording == [
		"Microphone (Webcam)", "Sonar - Media",
		"Microphone (RODE NT-USB)", "Sonar - Chat", "Sonar - Media",
	]


def test_a_device_the_config_names_wrong_is_answered_with_the_names_windows_has(recording: list[str]) -> None:
	transcription = Meeting()
	said = transcription.start(microphones=("Blue Yeti",), speakers=())
	assert "Microphone (RODE NT-USB), Microphone (Webcam)" in said
	assert not transcription.running.is_set()
	assert not recording


def test_a_name_that_matches_several_devices_is_answered_with_them_and_records_nothing(recording: list[str]) -> None:
	said = Meeting().start(microphones=(), speakers=("Sonar",))
	assert "Sonar - Chat, Sonar - Media" in said
	assert not recording


def test_a_device_name_with_a_lone_parenthesis_is_answered_with_the_names_windows_has(recording: list[str]) -> None:
	said = Meeting().start(microphones=(), speakers=("Speakers (Realtek",))
	assert "Sonar - Chat, Sonar - Media" in said
	assert not recording


class Segment:
	def __init__(self, text: str) -> None:
		self.text = text


class Whisper:
	""" Hears in each sentence the number its samples hold. """

	def transcribe(self, audio: Audio, **_options: object) -> tuple[list[Segment], None]:
		return [Segment(f"sentence {int(audio[0])}")], None


@pytest.fixture
def pc_speaking(recording: list[str], tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[Audio]:
	""" The PC playing three sentences of ten frames each, the first said by one voice, the others by another.
	Gives the sound its voices were told apart in, the transcriptions going to `tmp_path`. """
	told_apart: list[Audio] = []

	def played(device: Device) -> Iterator[Audio]:
		frames = [np.full(FRAME, number, dtype=np.float32) for number in (1, 2, 3) for _ in range(10)]
		return iter(frames if device.name.startswith("Sonar") else [])

	def sentences(frames: Iterator[Audio], pause_s: float) -> Iterator[Speech]:
		window: list[Audio] = []
		for frame in frames:
			window.append(frame)
			if len(window) == 10:
				yield Speech(np.concatenate(window), ended=True)
				window = []

	def documents(_location: object) -> str:
		return str(tmp_path)

	def turns(audio: Audio) -> list[Turn]:
		told_apart.append(audio)
		return [Turn(0.0, 0.3, 7), Turn(0.33, 1.0, 4)]

	monkeypatch.setattr(meeting.QStandardPaths, "writableLocation", documents)
	monkeypatch.setattr(meeting, "recorded", played)
	monkeypatch.setattr(meeting, "utterances", sentences)
	monkeypatch.setattr(meeting, "load_whisper", Whisper)
	monkeypatch.setattr(meeting, "speaker_turns", turns)
	return told_apart


def written(path: Path) -> list[str]:
	return [line.split("] ")[1] for line in path.read_text(encoding="utf-8").splitlines()]


def test_once_stopped_a_copy_names_the_speakers_of_the_pc_and_the_transcription_stays_as_it_was(pc_speaking: list[Audio]) -> None:
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",), diarization=True)
	for thread in transcription.threads:
		thread.join()
	transcription.stop()
	transcription.naming.join()
	assert written(transcription.path) == [f"PC{tr(': ', ' : ')}sentence {n}" for n in (1, 2, 3)]
	assert written(meeting.speakers_path(transcription.path)) == [
		tr("Person 1: sentence 1", "Personne 1 : sentence 1"),
		*(tr(f"Person 2: sentence {n}", f"Personne 2 : sentence {n}") for n in (2, 3)),
	]
	assert [audio[::FRAME * 10].tolist() for audio in pc_speaking] == [[1.0, 2.0, 3.0]]


def test_without_the_option_the_pc_sound_is_neither_kept_nor_told_apart(pc_speaking: list[Audio]) -> None:
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",))
	for thread in transcription.threads:
		thread.join()
	transcription.stop()
	assert not transcription.naming.is_alive()
	assert len(written(transcription.path)) == 3
	assert not meeting.speakers_path(transcription.path).exists()
	assert not pc_speaking


def test_the_only_sentence_of_the_pc_still_transcribed_when_it_stops_is_named_in_the_copy(
	pc_speaking: list[Audio], monkeypatch: pytest.MonkeyPatch,
) -> None:
	transcribing, stopped = threading.Event(), threading.Event()

	class Slow(Whisper):
		def transcribe(self, audio: Audio, **_options: object) -> tuple[list[Segment], None]:
			transcribing.set()
			stopped.wait(timeout=5)
			return super().transcribe(audio)

	def one_sentence(device: Device) -> Iterator[Audio]:
		return iter([np.full(FRAME, 1, dtype=np.float32) for _ in range(10)] if device.name.startswith("Sonar") else [])

	monkeypatch.setattr(meeting, "load_whisper", Slow)
	monkeypatch.setattr(meeting, "recorded", one_sentence)
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",), diarization=True)
	assert transcribing.wait(timeout=5)
	transcription.stop()
	stopped.set()
	transcription.naming.join(timeout=5)
	assert written(meeting.speakers_path(transcription.path)) == [tr("Person 1: sentence 1", "Personne 1 : sentence 1")]


class Response(io.BytesIO):
	""" What urlopen gives, the bytes of a file. """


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


class Program:
	""" NeMo-Speech.cpp as `subprocess.Popen` starts it: its runs recorded in `runs`, a diarization writing three turns,
	or what `failure` says, a `TimeoutExpired` to raise on the first wait or a code and an error output to end with. """
	runs: ClassVar[list[list[str]]] = []
	failure: ClassVar[subprocess.TimeoutExpired | tuple[int, str] | None] = None

	def __init__(self, command: list[str], **options: object) -> None:
		self.command, self.returncode, self.killed = command, 0, False
		Program.runs.append(command)

	def communicate(self, timeout: float | None = None) -> tuple[str, str]:
		if self.command[2] == "pull":
			return "", ""
		if isinstance(Program.failure, subprocess.TimeoutExpired) and not self.killed:
			raise Program.failure
		if isinstance(Program.failure, tuple):
			self.returncode = Program.failure[0]
			return "", Program.failure[1]
		assert sf.info(self.command[3]).duration == pytest.approx(2.0)
		Path(self.command[self.command.index("--output") + 1]).write_text(
			"SPEAKER meeting 1 0.000 1.000 <NA> <NA> speaker_2 <NA> <NA>\n"
			"SPEAKER meeting 1 1.300 0.500 <NA> <NA> speaker_2 <NA> <NA>\n"
			"SPEAKER meeting 1 1.000 0.300 <NA> <NA> speaker_5 <NA> <NA>\n",
			encoding="utf-8",
		)
		return "", ""

	def kill(self) -> None:
		self.killed = True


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
	assert nemo_speech[1][nemo_speech[1].index("--device") + 1] == "cpu"
	assert nemo_speech[1][nemo_speech[1].index("--preset") + 1] == "v3-offline"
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


def test_a_program_still_running_when_the_app_quits_is_killed_and_said(
	pc_speaking: list[Audio], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	telling, quit_app = threading.Event(), threading.Event()
	child = Program(["nemo-speech", "--quiet", "diarize"])

	def slow(audio: Audio) -> list[Turn]:
		diarization.RUNNING.add(child)  # pyright: ignore[reportArgumentType]
		telling.set()
		quit_app.wait(timeout=5)
		raise diarization.DiarizationError("NeMo-Speech.cpp diarize failed with code 1: killed")

	monkeypatch.setattr(meeting, "speaker_turns", slow)
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",), diarization=True)
	for thread in transcription.threads:
		thread.join()
	transcription.stop()
	assert telling.wait(timeout=5)
	transcription.close()
	assert child.killed
	assert "no copy naming them is written" in caplog.text
	quit_app.set()
	transcription.naming.join()
	diarization.RUNNING.discard(child)


def test_a_copy_that_cannot_be_written_is_logged(
	pc_speaking: list[Audio], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",), diarization=True)
	for thread in transcription.threads:
		thread.join()
	meeting.speakers_path(transcription.path).mkdir()
	transcription.stop()
	transcription.naming.join()
	assert "could not be told apart" in caplog.text
	assert written(transcription.path) == [f"PC{tr(': ', ' : ')}sentence {n}" for n in (1, 2, 3)]


def test_when_the_voices_cannot_be_told_apart_the_transcription_stays_and_one_line_is_logged(
	pc_speaking: list[Audio], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	def killed(audio: Audio) -> list[Turn]:
		raise diarization.DiarizationError("NeMo-Speech.cpp diarize was stopped after 61 s")

	monkeypatch.setattr(meeting, "speaker_turns", killed)
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",), diarization=True)
	for thread in transcription.threads:
		thread.join()
	transcription.stop()
	transcription.naming.join()
	assert written(transcription.path) == [f"PC{tr(': ', ' : ')}sentence {n}" for n in (1, 2, 3)]
	assert not meeting.speakers_path(transcription.path).exists()
	assert [record.getMessage().count("\n") for record in caplog.records] == [0]
	assert "stopped after 61 s" in caplog.text


def test_a_meeting_stopped_then_started_again_at_once_ends_the_threads_of_the_first(
	recording: list[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
	""" The first meeting's threads, still reading frames when the second starts, end on their own stop. """
	def endless(_device: Device) -> Iterator[Audio]:
		while True:
			yield np.zeros(FRAME, dtype=np.float32)

	monkeypatch.setattr(meeting, "recorded", endless)
	transcription = Meeting()
	transcription.start(microphones=(), speakers=())
	first = transcription.threads
	transcription.stop()
	transcription.start(microphones=(), speakers=())
	for thread in first:
		thread.join(timeout=5)
	assert not any(thread.is_alive() for thread in first)
	transcription.stop()


def test_several_devices_on_one_side_each_name_their_lines_and_a_lone_one_keeps_me_or_pc(
	recording: list[str], monkeypatch: pytest.MonkeyPatch,
) -> None:
	labels: list[str] = []
	monkeypatch.setattr(Meeting, "transcribe", lambda _self, speaker, *_: labels.append(speaker))  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	transcription = Meeting()
	transcription.start(microphones=("RODE",), speakers=("Chat", "Media"))
	for thread in transcription.threads:
		thread.join(timeout=5)
	transcription.stop()
	assert sorted(labels) == sorted([tr("Me", "Moi"), "PC (Chat)", "PC (Media)"])


class Stream:
	""" A recorder of soundcard giving its frames then zeros, as a stalled stream does, or failing to open. """

	def __init__(self, frames: list[float], *, fails: bool = False) -> None:
		self.frames = iter(frames)
		self.fails = fails

	def __enter__(self) -> Self:
		if self.fails:
			raise RuntimeError("AUDCLNT_E_DEVICE_INVALIDATED")
		return self

	def __exit__(self, *_: object) -> None:
		pass

	def record(self, numframes: int) -> np.ndarray[tuple[int, int], np.dtype[np.float32]]:
		return np.full((numframes, 2), next(self.frames, 0.0), dtype=np.float32)


class Recorded:
	""" A device of soundcard whose successive streams are given, counting how many were opened. """

	def __init__(self, streams: list[Stream], *, isloopback: bool = False) -> None:
		self.name = "Microphone (RODE NT-USB)"
		self.isloopback = isloopback
		self.streams = iter(streams)
		self.opened = 0

	def recorder(self, samplerate: int, channels: int, blocksize: int) -> Stream:
		self.opened += 1
		return next(self.streams)


def levels(device: Recorded, count: int) -> list[float]:
	return [float(frame[0]) for frame in itertools.islice(audio.recorded(device), count)]  # pyright: ignore[reportArgumentType]


def test_a_microphone_that_stalls_or_fails_is_opened_again(monkeypatch: pytest.MonkeyPatch) -> None:
	""" A stalled stream gives zeros for `STALL_S` before the next one opens, a failed one a single zero. """
	def rest(_seconds: float) -> None:
		pass

	monkeypatch.setattr(audio.time, "sleep", rest)
	stall = round(audio.STALL_S * RATE / FRAME)
	device = Recorded([Stream([0.5]), Stream([], fails=True), Stream([0.25])])
	assert levels(device, 1 + stall + 2) == [0.5, *[0.0] * stall, 0.0, 0.25]
	assert device.opened == 3


def test_a_device_that_keeps_failing_still_gives_frames_so_a_stopped_meeting_ends_its_thread(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	def rest(_seconds: float) -> None:
		pass

	monkeypatch.setattr(audio.time, "sleep", rest)
	device = Recorded([Stream([], fails=True)] * 3)
	assert levels(device, 3) == [0.0] * 3


def test_a_muted_microphone_is_warned_about_once_per_silence(caplog: pytest.LogCaptureFixture) -> None:
	""" Two silent streams, one that is heard before falling silent, and a last one: two silences. """
	stall = round(audio.STALL_S * RATE / FRAME)
	device = Recorded([Stream([]), Stream([]), Stream([0.5]), Stream([])])
	levels(device, 3 * stall + 2)
	assert device.opened == 4
	assert sum("silent for" in record.getMessage() for record in caplog.records) == 2


def test_speakers_playing_nothing_keep_their_stream() -> None:
	device = Recorded([Stream([])], isloopback=True)
	count = 10 * round(audio.STALL_S * RATE / FRAME)
	assert levels(device, count) == [0.0] * count
	assert device.opened == 1


class Process:
	""" A process of her voice, the engine or the translator, that only records being killed. """

	def __init__(self) -> None:
		self.killed = False

	def kill(self) -> None:
		self.killed = True


class FakeSynthesizer(Synthesizer):
	""" An engine that records being readied and stopped, and says each sentence as a fifth of a second of silence. """

	def __init__(self, starting: Callable[[], None] = lambda: None) -> None:
		self.starting = starting
		self.readied: list[int] = []
		self.stopped = 0

	@override
	def ready(self, style: int) -> None:
		self.starting()
		self.readied.append(style)

	@override
	def synthesize(self, text: str, style: int) -> Spoken:
		return Spoken(np.zeros(4800, np.float32), 24000, ((0.0, "a"), (0.1, "")))

	@override
	def stop(self) -> None:
		self.stopped += 1


def test_her_voice_switched_off_hushes_her_and_stops_its_processes() -> None:
	voice = Voice(None, 1.0)
	engine, translator = FakeSynthesizer(), Process()
	voice.synthesizer, voice.translator.process = engine, translator  # pyright: ignore[reportAttributeAccessIssue]
	voice.on = True
	voice.switch(on=False, style=1)
	assert (engine.stopped, translator.killed) == (1, True)


def test_an_engine_still_starting_when_her_voice_is_switched_off_is_stopped() -> None:
	voice = Voice(None, 1.0)
	voice.on = True
	voice.synthesizer = engine = FakeSynthesizer(lambda: voice.switch(on=False, style=1))
	voice.ready_engine(1)
	assert engine.readied == [1]
	assert engine.stopped == 2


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


class Speaker:
	""" The sound device her voice opens, which tells when she makes a sound. """

	def __init__(self, played: threading.Event) -> None:
		self.played = played

	def __enter__(self) -> Self:
		return self

	def __exit__(self, *_error: object) -> None:
		return None

	def write(self, _sound: object) -> None:
		self.played.set()


def speaking_voice(ears: Listener, monkeypatch: pytest.MonkeyPatch) -> tuple[Voice, threading.Event]:
	""" Her voice on, waiting for `ears`, with the translator, the engine and the sound device replaced at their boundary. """
	played = threading.Event()

	def speaker(**_settings: object) -> Speaker:
		return Speaker(played)

	def spoken(text: str, translate: object) -> str:
		return "こんにちは。"

	monkeypatch.setattr(speech_module, "spoken", spoken)
	monkeypatch.setattr(speech_module.sd, "OutputStream", speaker)
	voice = Voice(None, 1.0, ears.wait_for_user)
	voice.synthesizer = FakeSynthesizer()
	voice.on = True
	return voice, played


def test_a_line_ready_while_the_keys_are_held_waits_until_what_they_held_is_handled(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	ears = listener(sent, monkeypatch)
	voice, played = speaking_voice(ears, monkeypatch)
	frame: Audio = np.zeros(160, np.float32)

	def transcribe(whisper: object, audio: Audio, language: str | None, _spelled: str = "") -> tuple[str, str, float]:
		assert not played.wait(0.3), "She spoke before the held request was handled"
		return "Quelle heure est-il ?", "fr", 1.0

	def frames() -> Iterator[Audio]:
		ears.holding.set()
		ears.press()
		voice.say("Hello.", 1)
		yield frame
		assert not played.wait(0.5), "She spoke while the keys were held"
		ears.holding.clear()
		yield frame

	monkeypatch.setattr(listener_module, "transcribe", transcribe)
	monkeypatch.setattr(listener_module, "has_voice", voiced)
	list(ears.held_apart(frames(), whisper=None))  # pyright: ignore[reportArgumentType]
	assert sent == ["Quelle heure est-il ?"]
	assert played.wait(5)


def test_a_press_too_short_for_the_microphone_to_see_keeps_her_quiet_only_until_its_next_sound(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	ears = listener([], monkeypatch)
	voice, played = speaking_voice(ears, monkeypatch)
	ears.press()
	voice.say("Hello.", 1)
	assert not played.wait(0.3)
	list(ears.held_apart(iter([np.zeros(160, np.float32)]), whisper=None))  # pyright: ignore[reportArgumentType]
	assert played.wait(5)


def test_her_voice_stops_waiting_for_ears_that_never_handle_the_keys_once_they_are_released(
	monkeypatch: pytest.MonkeyPatch,
) -> None:
	ears = listener([], monkeypatch)
	monkeypatch.setattr(listener_module, "HANDLING_S", 0.2)
	ears.holding.set()
	ears.press()
	threading.Timer(0.3, ears.holding.clear).start()
	started = time.monotonic()
	ears.wait_for_user()
	assert 0.4 < time.monotonic() - started < 3

