""" Who speaks when in what the PC played during a meeting, by sherpa-onnx:
pyannote's segmentation, then a voice print per segment, clustered.
Experimental: short sentences of one voice can still be split into several. """
# Imports
import hashlib
import io
import tarfile
import urllib.request
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import sherpa_onnx

from clairechan.config import APP_DATA

# Constants
RELEASES: str = "https://github.com/k2-fsa/sherpa-onnx/releases/download"
SEGMENTATION_URL: str = f"{RELEASES}/speaker-segmentation-models/sherpa-onnx-pyannote-segmentation-3-0.tar.bz2"
""" pyannote's segmentation 3.0 (MIT), converted to ONNX by sherpa-onnx. """
SEGMENTATION_SHA256: str = "24615ee884c897d9d2ba09bb4d30da6bb1b15e685065962db5b02e76e4996488"
EMBEDDING_URL: str = f"{RELEASES}/speaker-recongition-models/3dspeaker_speech_campplus_sv_en_voxceleb_16k.onnx"
""" 3D-Speaker's CAM++ (Apache 2.0), trained on VoxCeleb's voices. """
EMBEDDING_SHA256: str = "98daf9bcf1c8abf3db374fec4c27a5eda7c58705bb3f180d057b085a72a88bb5"
MODEL: Path = APP_DATA / "diarization"
SEGMENTATION: Path = MODEL / "segmentation.onnx"
EMBEDDING: Path = MODEL / "embedding.onnx"
THRESHOLD: float = 0.9
""" Distance under which two voice prints are one speaker: lower finds more speakers. 0.9 found 5 in sherpa-onnx's sample of 4. """


# Classes
@dataclass(frozen=True)
class Turn:
	start: float
	end: float
	speaker: int


# Functions
def speaker_turns(audio: np.ndarray[tuple[int], np.dtype[np.float32]]) -> list[Turn]:
	""" The turns of each speaker in 16 kHz audio, the models downloaded on the first call (35 MB). """
	if not (SEGMENTATION.exists() and EMBEDDING.exists()):
		download_models()
	config = sherpa_onnx.OfflineSpeakerDiarizationConfig(
		segmentation=sherpa_onnx.OfflineSpeakerSegmentationModelConfig(
			pyannote=sherpa_onnx.OfflineSpeakerSegmentationPyannoteModelConfig(model=str(SEGMENTATION)),
		),
		embedding=sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(EMBEDDING)),
		clustering=sherpa_onnx.FastClusteringConfig(num_clusters=-1, threshold=THRESHOLD),
		min_duration_on=0.3,
		min_duration_off=0.5,
	)
	result = sherpa_onnx.OfflineSpeakerDiarization(config).process(audio)
	return [Turn(segment.start, segment.end, segment.speaker) for segment in result.sort_by_start_time()]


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


def download_models() -> None:
	""" Downloads both models, each checked then renamed into place, so an interrupted download leaves none half written. """
	MODEL.mkdir(parents=True, exist_ok=True)
	with tarfile.open(fileobj=io.BytesIO(downloaded(SEGMENTATION_URL, SEGMENTATION_SHA256)), mode="r:bz2") as archive:
		model = next(member for member in archive.getmembers() if Path(member.name).name == "model.onnx")
		file = archive.extractfile(model)
		if file is None:
			raise ValueError(f"{SEGMENTATION_URL} holds no model.onnx")
		write_whole(SEGMENTATION, file.read())
	write_whole(EMBEDDING, downloaded(EMBEDDING_URL, EMBEDDING_SHA256))


def downloaded(url: str, sha256: str) -> bytes:
	""" The file at the URL, `ValueError` when it is not the one whose SHA-256 is given, as a truncated download is not. """
	with urllib.request.urlopen(url, timeout=60) as response:
		data: bytes = response.read()
	if hashlib.sha256(data).hexdigest() != sha256:
		raise ValueError(f"{url} does not have the expected SHA-256")
	return data


def write_whole(path: Path, data: bytes) -> None:
	""" Writes a file beside the path then renames it, so the path never holds part of the data. """
	partial = path.with_name(f"{path.name}.part")
	partial.write_bytes(data)
	partial.replace(path)

