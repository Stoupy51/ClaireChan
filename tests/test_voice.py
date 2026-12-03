""" A spoken request kept open across pauses until its closing words or a long silence. """
# Imports
import hashlib
import io
import itertools
import tarfile
import threading
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest

import clairechan.config
from clairechan import i18n
from clairechan.actions import PHRASES
from clairechan.config import DEFAULTS, Config, save_setting
from clairechan.i18n import tr
from clairechan.voice import audio, diarization, listener as listener_module, meeting
from clairechan.voice.audio import FRAME, RATE, Audio, Speech
from clairechan.voice.diarization import Turn
from clairechan.voice.listener import SPELLING, Listener
from clairechan.voice.meeting import Meeting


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


def test_the_sentence_given_to_whisper_as_context_does_not_wake_her_when_it_writes_it_back(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	voice.hear(SPELLING, "en", ended=True)
	assert voice.awake_until == 0.0


def test_the_volume_is_set_in_the_config_whether_or_not_the_file_has_the_key(tmp_path: Path) -> None:
	config = tmp_path / "config.toml"
	config.write_text('cancel = "stop"\n', encoding="utf-8")
	save_setting("volume", "0.50", config)
	save_setting("volume", "0.25", config)
	assert config.read_text(encoding="utf-8") == 'cancel = "stop"\n\nvolume = 0.25\n'


def oui(whisper: object, audio: Audio, language: str | None) -> tuple[str, str, float]:
	return "oui", "fr", 1.0


def voiced(frames: list[Audio]) -> bool:
	return True


def silent(frames: list[Audio]) -> bool:
	return False


def test_the_sound_said_while_the_keys_are_held_is_one_request_sent_on_their_release(monkeypatch: pytest.MonkeyPatch) -> None:
	sent: list[str] = []
	voice = listener(sent, monkeypatch)
	frame: Audio = np.zeros(160, np.float32)

	def transcribe(whisper: object, audio: Audio, language: str | None) -> tuple[str, str, float]:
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
	""" The devices of a PC with two microphones and two outputs, the loopback of an output named as the output itself. """
	microphones = (Device("Microphone (RODE NT-USB)"), Device("Microphone (Webcam)"))
	speakers = (Device("Sonar - Chat"), Device("Sonar - Media"))

	def default_microphone(self) -> Device:
		return self.microphones[1]

	def default_speaker(self) -> Device:
		return self.speakers[1]

	def get_speaker(self, name: str) -> Device:
		matching = [device for device in self.speakers if name in device.name]
		if not matching:
			raise IndexError(name)
		return matching[0]

	def get_microphone(self, name: str, include_loopback: bool = False) -> Device:
		devices = [*self.microphones, *(self.speakers if include_loopback else ())]
		matching = [device for device in devices if name == device.id or name in device.name]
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


def test_models_are_written_only_once_checked_whole(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	packed = io.BytesIO()
	with tarfile.open(fileobj=packed, mode="w:bz2") as archive:
		member = tarfile.TarInfo("sherpa-onnx-pyannote-segmentation-3-0/model.onnx")
		member.size = len(b"segmentation")
		archive.addfile(member, io.BytesIO(b"segmentation"))
	files = {diarization.SEGMENTATION_URL: packed.getvalue(), diarization.EMBEDDING_URL: b"embed"}

	def urlopen(url: str, timeout: float) -> Response:
		return Response(files[url])

	monkeypatch.setattr(diarization.urllib.request, "urlopen", urlopen)
	monkeypatch.setattr(diarization, "MODEL", tmp_path)
	monkeypatch.setattr(diarization, "SEGMENTATION", tmp_path / "segmentation.onnx")
	monkeypatch.setattr(diarization, "EMBEDDING", tmp_path / "embedding.onnx")
	monkeypatch.setattr(diarization, "SEGMENTATION_SHA256", hashlib.sha256(packed.getvalue()).hexdigest())
	monkeypatch.setattr(diarization, "EMBEDDING_SHA256", hashlib.sha256(b"embedding").hexdigest())
	with pytest.raises(ValueError, match="SHA-256"):
		diarization.download_models()
	assert sorted(path.name for path in tmp_path.iterdir()) == ["segmentation.onnx"]

	files[diarization.EMBEDDING_URL] = b"embedding"
	diarization.download_models()
	assert sorted(path.name for path in tmp_path.iterdir()) == ["embedding.onnx", "segmentation.onnx"]
	assert (tmp_path / "segmentation.onnx").read_bytes() == b"segmentation"
	assert (tmp_path / "embedding.onnx").read_bytes() == b"embedding"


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

	def __enter__(self) -> Stream:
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
	""" A stalled stream gives zeros for `STALL_S` before the next one opens, a failed one none. """
	def rest(_seconds: float) -> None:
		pass

	monkeypatch.setattr(audio.time, "sleep", rest)
	stall = round(audio.STALL_S * RATE / FRAME)
	device = Recorded([Stream([0.5]), Stream([], fails=True), Stream([0.25])])
	assert levels(device, 1 + stall + 1) == [0.5, *[0.0] * stall, 0.25]
	assert device.opened == 3


def test_speakers_playing_nothing_keep_their_stream() -> None:
	device = Recorded([Stream([])], isloopback=True)
	count = 10 * round(audio.STALL_S * RATE / FRAME)
	assert levels(device, count) == [0.0] * count
	assert device.opened == 1

