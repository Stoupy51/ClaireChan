""" Sound coming in: the microphone and the PC's own output, cut into sentences by Silero VAD for Whisper.

Whisper gets numpy arrays: faster-whisper's own decoding through PyAV crashes. On the GPU, cuDNN comes with ctranslate2's wheel
and cuBLAS from the CUDA Toolkit 12, which must be on the PATH.
"""
# Imports
import contextlib
import functools
import itertools
import logging
import queue
import re
import time
from collections.abc import Callable, Generator, Iterator
from dataclasses import dataclass
from typing import override

# Before soundcard: both set COM's thread mode on import, and `voice.mixer` needs the one comtypes sets
import comtypes
import ctranslate2
import numpy as np
import soundcard as sc
import sounddevice as sd
import tokenizers
from faster_whisper import WhisperModel
from faster_whisper.vad import get_vad_model

from clairechan.config import Config
from clairechan.i18n import tr
from clairechan.voice.devices import device_names

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
type Audio = np.ndarray[tuple[int], np.dtype[np.float32]]
type Features = np.ndarray[tuple[int, int], np.dtype[np.float32]]
RATE: int = 16000
FRAME: int = 512
""" Samples per VAD step, the window Silero expects at 16 kHz (32 ms). """
EARLY_CHECK_FRAMES: int = 40
""" Length (1.3 s) at which a sentence still being spoken is transcribed once, so she reacts to the wake phrase before it ends. """
VOICED_START: int = 8
""" Voiced frames in a row (250 ms) that start a sentence, and that a held key's sound needs to be sent. """
END_SILENCE: int = 16
""" Silent frames in a row (500 ms) that end a sentence. """
MEETING_PAUSE: int = 25
""" The same (800 ms) in a meeting: Whisper makes fewer mistakes on longer sentences, and nobody waits for the line. """
COMPARED: int = 16 * FRAME
""" Samples (half a second) over which the two channels of a device are compared. """
STALL_S: float = 2.0
""" Seconds without a frame after which the microphone's stream is considered dead. """
GPU: bool = ctranslate2.get_cuda_device_count() > 0
AUTO_WHISPER: dict[bool, str] = {True: "large-v3-turbo", False: "small"}
""" The model `whisper_model = "auto"` stands for, with an NVIDIA GPU or without one. """
""" Whether an NVIDIA GPU runs Whisper. The CPU, 30 times slower, runs a smaller model, and only after the wake phrase. """


# Classes
@dataclass(frozen=True)
class Speech:
	audio: Audio
	ended: bool
	""" False for the opening of a sentence still being spoken. """


class Whisper(WhisperModel):
	""" Whisper encoding a sentence once, where `transcribe` encodes it to detect its language and again for its text.

	The second time it leaves out the sentence's last frame (10 ms), so the first encoding serves for both.
	"""
	last: tuple[Features, ctranslate2.StorageView] | None = None
	hf_tokenizer: tokenizers.Tokenizer

	@override
	def encode(self, features: Features) -> ctranslate2.StorageView:
		# Read once: a meeting's other thread may put its own sentence there meanwhile
		last = self.last
		if last:
			differ = np.flatnonzero((features != last[0]).any(axis=0))
			if len(differ) <= 1 and not features[:, differ].any():
				return last[1]

		encoded = super().encode(features)
		self.last = (features, encoded)
		return encoded


# Functions
@functools.cache
def load_whisper() -> Whisper:
	""" Whisper of the config's `whisper_model`, shared by every caller and downloaded from Hugging Face on the first call:
	1.6 GB for `large-v3-turbo` on the GPU, 0.5 GB for `small` on the CPU.
	"""
	model, device, compute_type = whisper_setup(Config.load().whisper_model)
	return Whisper(model, device=device, compute_type=compute_type)


def whisper_setup(name: str, *, gpu: bool | None = None) -> tuple[str, str, str]:
	""" The model, device and compute type Whisper runs with for the config's `whisper_model`.

	On the CPU, `small` takes 4 s a sentence where `large-v3-turbo` takes 20, and `base` mistakes French for other languages.

	>>> whisper_setup("auto", gpu=True), whisper_setup("auto", gpu=False)
	(('large-v3-turbo', 'cuda', 'int8_float16'), ('small', 'cpu', 'int8'))
	>>> whisper_setup("medium", gpu=False)
	('medium', 'cpu', 'int8')
	"""
	gpu = GPU if gpu is None else gpu
	model = AUTO_WHISPER[gpu] if name in ("", "auto") else name
	return (model, "cuda", "int8_float16") if gpu else (model, "cpu", "int8")


def microphone() -> Iterator[Audio]:
	""" The microphone's frames, its stream opened again when it delivers none for `STALL_S`, as a restarted app's sometimes does. """
	frames: queue.Queue[Audio] = queue.Queue()

	def on_frame(data: Features, _count: int, _time: object, status: sd.CallbackFlags) -> None:
		if status:
			LOG.warning("Microphone stream status: %s", status)
		frames.put(data[:, 0].copy())

	while True:
		with sd.InputStream(samplerate=RATE, channels=1, dtype="float32", blocksize=FRAME, callback=on_frame), \
				contextlib.suppress(queue.Empty):
			LOG.info("Microphone opened")
			while True:
				yield frames.get(timeout=STALL_S)
		LOG.warning("Microphone silent for %.0f s, reopening", STALL_S)


def has_voice(frames: list[Audio]) -> bool:
	""" Whether the frames hold a voice, as many voiced ones in a row as a sentence needs to start. """
	return any(voiced >= VOICED_START for _, voiced, _ in voice_activity(iter(frames)))


def ends_silent(frames: list[Audio]) -> bool:
	""" Whether the frames end on a silence long enough to end a sentence. """
	*_, (_, _, silent) = voice_activity(iter(frames))
	return silent >= END_SILENCE


def utterances(frames: Iterator[Audio], pause_s: float, end_silence: int = END_SILENCE) -> Iterator[Speech | None]:
	""" Sentences cut out of the frames: one starts after 250 ms above the threshold and ends after `end_silence` frames or 15 s.

	Each sentence reaching `EARLY_CHECK_FRAMES` is also yielded once before it ends, and None once `pause_s` pass without a voice.
	"""
	speech: list[Audio] = []
	for window, voiced, silent in voice_activity(frames):
		if speech:
			speech.append(window[-1])
		elif voiced >= VOICED_START:
			speech = list(window)
		elif silent == round(pause_s * RATE / FRAME):
			yield None
			continue
		else:
			continue

		ended = silent >= end_silence or len(speech) >= 15 * RATE // FRAME
		if ended or len(speech) == EARLY_CHECK_FRAMES:
			yield Speech(audio=np.concatenate(speech), ended=ended)
		if ended:
			speech = []


def voice_activity(frames: Iterator[Audio]) -> Iterator[tuple[list[Audio], int, int]]:
	""" Each frame at the end of the half second before it, with how many frames in a row Silero VAD found voiced and silent. """
	vad = get_vad_model()
	window: list[Audio] = []
	voiced = silent = 0
	for frame in frames:
		window = [*window[-15:], frame]
		probability = float(vad(np.concatenate(window))[-1])
		voiced = voiced + 1 if probability > 0.5 else 0
		silent = silent + 1 if probability < 0.35 else 0
		yield window, voiced, silent


def sound_device(name: str, *, speakers: bool) -> sc.Microphone:
	""" A microphone, or speakers recorded by WASAPI loopback, found by part of its name as Windows shows it.
	Windows' default when the name is empty, `IndexError` when none matches. """
	if speakers:
		return sc.get_microphone((sc.get_speaker(name) if name else sc.default_speaker()).id, include_loopback=True)
	return sc.get_microphone(name) if name else sc.default_microphone()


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


def recorded(find: Callable[[], sc.Microphone]) -> Iterator[Audio]:
	""" What the device `find` gives hears or plays, at the microphone's rate, silence included, for as long as it is read.

	It is looked up and opened again when it fails, as an unplugged one does, with a frame of silence per try so the reader can stop.
	"""
	# soundcard reaches Core Audio from the thread that reads this, which refuses when the thread has not joined COM
	with contextlib.suppress(OSError):
		comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)

	# A muted microphone is reopened for as long as it is: only the start of its silence is logged
	muted = False
	while True:
		try:
			muted = yield from stream(find(), find, muted=muted)
		except Exception as error:  # noqa: BLE001 # soundcard raises many types, and none may end a transcription
			LOG.warning("A recording failed, reopening in %.0f s: %s", STALL_S, error)
			time.sleep(STALL_S)
			yield np.zeros(FRAME, dtype=np.float32)


def stream(device: sc.Microphone, find: Callable[[], sc.Microphone], *, muted: bool) -> Generator[Audio, None, bool]:
	""" The frames of the device until it is to be opened again: once `find` gives another one, as Windows' default becomes,
	or after `STALL_S` of zeros from a microphone, which soundcard gives when its stream delivers nothing.
	Returns whether it ends on such a silence, `muted` saying the one before did. """
	stall = round(STALL_S * RATE / FRAME)
	silent = 0
	heard: Features = np.zeros((COMPARED, 2), dtype=np.float32)
	# WASAPI records garbage on a single channel, so both are recorded
	with device.recorder(samplerate=RATE, channels=2, blocksize=FRAME) as recorder:
		if not muted:
			LOG.info("Recording %s", device.name)
		for count in itertools.count(1):
			heard = np.concatenate([heard[FRAME:], recorder.record(numframes=FRAME)])
			frame = mono(heard)
			silent = 0 if frame.any() else silent + 1
			muted = muted and silent > 0
			yield frame

			if silent >= stall and not device.isloopback:
				break
			if count % stall == 0 and find().id != device.id:
				return False

	if not muted:
		LOG.warning("%s silent for %.0f s, reopening until it is heard", device.name, STALL_S)
	return True


def mono(heard: Features) -> Audio:
	""" The last frame of the two channels as one: their average, or the left one alone while the right plays it shifted in time.

	Averaged, the two would muffle each other. Firefox shifts the channels of a call that way, by up to 25 ms in an hour:
	https://bugzilla.mozilla.org/show_bug.cgi?id=1978259

	Args:
		heard: The last `COMPARED` samples, a column per channel.

	>>> sound = np.random.default_rng(0).normal(size=COMPARED + 100).astype(np.float32)
	>>> late, voice = sound[:COMPARED], sound[100:]
	>>> bool((mono(np.stack([late, voice], axis=1)) == late[-FRAME:]).all())
	True
	>>> bool((mono(np.stack([voice, voice / 2], axis=1)) == voice[-FRAME:] * 0.75).all())
	True
	"""
	frame = heard[-FRAME:]
	left, right = np.fft.rfft(heard, 2 * COMPARED, axis=0).T
	alike = np.fft.irfft(left.conj() * right)
	best = alike.max()
	# At its best shift, the same sound on both channels gives half their energy: normal stereo gives less, or does best unshifted
	if alike[0] < 0.9 * best and best > 0.8 * np.square(heard).sum() / 2:
		return frame[:, 0].copy()
	return frame.mean(axis=1)

