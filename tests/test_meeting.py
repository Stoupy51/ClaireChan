""" A meeting's transcription: the devices it records, its lines and the copy naming the speakers of the PC. """
# Imports
import os
import re
import sys
import threading
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest
from fake_nemo import Program
from waiting import eventually

from clairechan.i18n import tr
from clairechan.voice import audio, diarization, meeting
from clairechan.voice.audio import FRAME, Audio, Speech
from clairechan.voice.diarization import Turn
from clairechan.voice.meeting import Meeting


# Classes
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

	def get_microphone(self, name: str, include_loopback: bool = False) -> Device:  # noqa: FBT001, FBT002 # the signature of soundcard's get_microphone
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


class Segment:
	def __init__(self, text: str) -> None:
		self.text = text


class Whisper:
	""" Hears in each sentence the number its samples hold. """

	def detect_language(self, audio: Audio) -> tuple[str, float, list[tuple[str, float]]]:
		return "ja", 1.0, [("ja", 1.0)]

	def transcribe(self, audio: Audio, **_options: object) -> tuple[list[Segment], None]:
		return [Segment(f"sentence {int(audio[0])}")], None


# Functions
@pytest.fixture
def recording(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[str]:
	""" The names of the devices a meeting records, with the sound and Whisper left out, its transcriptions going to `tmp_path`. """
	recorded: list[str] = []

	def documents(_location: object) -> str:
		return str(tmp_path)

	def record(find: Callable[[], Device]) -> Iterator[Audio]:
		recorded.append(find().name)
		return iter(())

	monkeypatch.setattr(meeting, "STATE", tmp_path / "meeting.json")
	monkeypatch.setattr(meeting.QStandardPaths, "writableLocation", documents)
	sound_card = SoundCard()
	monkeypatch.setattr(audio, "sc", sound_card)
	# voice/devices.py imports soundcard only when it lists the devices
	monkeypatch.setitem(sys.modules, "soundcard", sound_card)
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


@pytest.mark.parametrize(("microphones", "speakers", "listed"), [
	(("Blue Yeti",), (), "Microphone (RODE NT-USB), Microphone (Webcam)"),
	((), ("Sonar",), "Sonar - Chat, Sonar - Media"),
	((), ("Speakers (Realtek",), "Sonar - Chat, Sonar - Media"),
], ids=["unknown", "ambiguous", "lone-parenthesis"])
def test_a_device_the_config_names_wrongly_is_answered_with_the_names_windows_has(
	microphones: tuple[str, ...], speakers: tuple[str, ...], listed: str, recording: list[str],
) -> None:
	transcription = Meeting()
	said = transcription.start(microphones=microphones, speakers=speakers)
	assert listed in said
	assert not transcription.running.is_set()
	assert not recording


@pytest.fixture
def pc_speaking(recording: list[str], monkeypatch: pytest.MonkeyPatch) -> list[Audio]:
	""" The PC playing three sentences of ten frames each, the first said by one voice, the others by another.
	Gives the sound its voices were told apart in. """
	told_apart: list[Audio] = []

	def played(find: Callable[[], Device]) -> Iterator[Audio]:
		frames = [np.full(FRAME, number, dtype=np.float32) for number in (1, 2, 3) for _ in range(10)]
		return iter(frames if find().name.startswith("Sonar") else [])

	def sentences(frames: Iterator[Audio], pause_s: float, end_silence: int) -> Iterator[Speech]:
		window: list[Audio] = []
		for frame in frames:
			window.append(frame)
			if len(window) == 10:
				yield Speech(np.concatenate(window), ended=True)
				window = []

	def turns(audio: Audio) -> list[Turn]:
		told_apart.append(audio)
		return [Turn(0.0, 0.3, 7), Turn(0.33, 1.0, 4)]

	monkeypatch.setattr(meeting, "recorded", played)
	monkeypatch.setattr(meeting, "utterances", sentences)
	monkeypatch.setattr(meeting, "load_whisper", Whisper)
	monkeypatch.setattr(meeting, "speaker_turns", turns)
	return told_apart


def ended(threads: list[threading.Thread], what: str) -> None:
	""" Waits for the threads of a meeting to end, and fails the test saying what it waited for if they do not. """
	eventually(lambda: not any(thread.is_alive() for thread in threads), f"{what} to end")


def written(path: Path) -> list[str]:
	return [line.split("] ")[1] for line in path.read_text(encoding="utf-8").splitlines()]


@pytest.mark.parametrize("away", [0.0, meeting.FRESH_S + 1], ids=["restart", "long-after"])
def test_a_transcription_cut_by_a_restart_goes_on_into_its_file_until_it_is_stopped(recording: list[str], away: float) -> None:
	loaded = threading.Event()
	loaded.set()
	before = Meeting()
	before.start(microphones=("RODE",), speakers=())
	ended(before.threads, "the transcription threads")
	last_sign = time.time() - away
	os.utime(meeting.STATE, (last_sign, last_sign))

	after = Meeting()
	after.resume(loaded)
	ended(after.threads, "the resumed threads")
	if away:
		assert not after.running.is_set() and not meeting.STATE.exists()
		return
	assert after.running.is_set() and after.path == before.path
	assert recording == ["Microphone (RODE NT-USB)", "Sonar - Media"] * 2
	assert len(written(after.path)) == 1

	after.stop()
	last = Meeting()
	last.resume(loaded)
	assert not last.running.is_set()


def test_a_sentence_whisper_fails_on_is_lost_and_the_transcription_goes_on(
	pc_speaking: list[Audio], monkeypatch: pytest.MonkeyPatch,
) -> None:
	class Failing(Whisper):
		def transcribe(self, audio: Audio, **_options: object) -> tuple[list[Segment], None]:
			if audio[0] == 2:
				raise RuntimeError("CUDA out of memory")
			return super().transcribe(audio)

	monkeypatch.setattr(meeting, "load_whisper", Failing)
	monkeypatch.setattr(meeting, "STALL_S", 0)
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",))
	ended(transcription.threads, "the transcription threads")
	assert written(transcription.path) == [f"PC{tr(': ', ' : ')}sentence {n}" for n in (1, 3)]


def test_a_doubtful_sentence_takes_a_language_already_spoken_and_a_clear_one_its_own(
	pc_speaking: list[Audio], monkeypatch: pytest.MonkeyPatch,
) -> None:
	guesses = {1: [("ja", 0.9), ("ru", 0.1)], 2: [("ru", 0.6), ("ja", 0.4)], 3: [("fr", 0.9), ("ja", 0.1)]}

	class Polyglot(Whisper):
		def detect_language(self, audio: Audio) -> tuple[str, float, list[tuple[str, float]]]:
			return *guesses[int(audio[0])][0], guesses[int(audio[0])]

		def transcribe(self, audio: Audio, **options: object) -> tuple[list[Segment], None]:
			return [Segment(str(options["language"]))], None

	monkeypatch.setattr(meeting, "load_whisper", Polyglot)
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",))
	ended(transcription.threads, "the transcription threads")
	assert written(transcription.path) == [f"PC{tr(': ', ' : ')}{language}" for language in ("ja", "ja", "fr")]


def test_once_stopped_a_copy_names_the_speakers_of_the_pc_and_the_transcription_stays_as_it_was(pc_speaking: list[Audio]) -> None:
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",), diarization=True)
	ended(transcription.threads, "the transcription threads")
	transcription.stop()
	ended([transcription.naming], "the copy naming the speakers")
	assert written(transcription.path) == [f"PC{tr(': ', ' : ')}sentence {n}" for n in (1, 2, 3)]
	assert written(meeting.speakers_path(transcription.path)) == [
		tr("Person 1: sentence 1", "Personne 1 : sentence 1"),
		*(tr(f"Person 2: sentence {n}", f"Personne 2 : sentence {n}") for n in (2, 3)),
	]
	assert [audio[::FRAME * 10].tolist() for audio in pc_speaking] == [[1.0, 2.0, 3.0]]


def test_without_the_option_the_pc_sound_is_neither_kept_nor_told_apart(pc_speaking: list[Audio]) -> None:
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",))
	ended(transcription.threads, "the transcription threads")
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

	def one_sentence(find: Callable[[], Device]) -> Iterator[Audio]:
		return iter([np.full(FRAME, 1, dtype=np.float32) for _ in range(10)] if find().name.startswith("Sonar") else [])

	monkeypatch.setattr(meeting, "load_whisper", Slow)
	monkeypatch.setattr(meeting, "recorded", one_sentence)
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",), diarization=True)
	assert transcribing.wait(timeout=5)
	transcription.stop()
	stopped.set()
	ended([transcription.naming], "the copy naming the speakers")
	assert written(meeting.speakers_path(transcription.path)) == [tr("Person 1: sentence 1", "Personne 1 : sentence 1")]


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
	ended(transcription.threads, "the transcription threads")
	transcription.stop()
	assert telling.wait(timeout=5)
	transcription.close()
	assert child.killed
	assert "no copy naming them is written" in caplog.text
	quit_app.set()
	ended([transcription.naming], "the copy naming the speakers")
	diarization.RUNNING.discard(child)


def test_a_copy_that_cannot_be_written_is_logged(pc_speaking: list[Audio], caplog: pytest.LogCaptureFixture) -> None:
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",), diarization=True)
	ended(transcription.threads, "the transcription threads")
	meeting.speakers_path(transcription.path).mkdir()
	transcription.stop()
	ended([transcription.naming], "the copy naming the speakers")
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
	ended(transcription.threads, "the transcription threads")
	transcription.stop()
	ended([transcription.naming], "the copy naming the speakers")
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


def test_a_pc_that_plays_nothing_once_it_stops_does_not_keep_the_copy_naming_its_speakers_waiting(
	pc_speaking: list[Audio], monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	release = threading.Event()

	def silent_after_speaking(find: Callable[[], Device]) -> Iterator[Audio]:
		if find().name.startswith("Sonar"):
			yield from (np.full(FRAME, number, dtype=np.float32) for number in (1, 2, 3) for _ in range(10))
			release.wait(timeout=10)

	monkeypatch.setattr(meeting, "recorded", silent_after_speaking)
	monkeypatch.setattr(meeting, "JOIN_S", 0.05)
	transcription = Meeting()
	transcription.start(microphones=(), speakers=("Chat",), diarization=True)
	eventually(lambda: len(transcription.lines) == 3, "its three sentences")
	transcription.stop()
	eventually(lambda: meeting.speakers_path(transcription.path).exists(), "the copy naming the speakers")
	assert "still waits for sound" in caplog.text
	release.set()
	ended(transcription.threads, "the transcription threads")


def test_several_devices_on_one_side_each_name_their_lines_and_a_lone_one_keeps_me_or_pc(
	pc_speaking: list[Audio], monkeypatch: pytest.MonkeyPatch,
) -> None:
	def one_sentence(_device: Device) -> Iterator[Audio]:
		return iter([np.full(FRAME, 1, dtype=np.float32) for _ in range(10)])

	monkeypatch.setattr(meeting, "recorded", one_sentence)
	transcription = Meeting()
	transcription.start(microphones=("RODE",), speakers=("Chat", "Media"))
	for thread in transcription.threads:
		thread.join(timeout=5)
	transcription.stop()
	said = tr(": ", " : ")
	assert sorted(written(transcription.path)) == sorted(
		f"{who}{said}sentence 1" for who in (tr("Me", "Moi"), "PC (Chat)", "PC (Media)")
	)

