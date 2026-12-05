""" The wake phrase spotted in the sound by a small model, so that a computer without an NVIDIA GPU runs Whisper only after it. """
# Imports
import io
import logging
import tarfile
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

import sherpa_onnx

from clairechan.config import APP_DATA
from clairechan.voice.audio import RATE, Audio

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
MODEL_URL: str = (
	"https://github.com/k2-fsa/sherpa-onnx/releases/download/kws-models/sherpa-onnx-kws-zipformer-gigaspeech-3.3M-2024-01-01.tar.bz2"
)
""" A keyword spotter trained on English speech, which spots any phrase written in its tokens: 2.5 % of one core while it listens. """
MODEL: Path = APP_DATA / "wake"
CHECKPOINT: str = "epoch-12-avg-2-chunk-16-left-64.int8.onnx"
FILES: tuple[str, ...] = ("tokens.txt", f"encoder-{CHECKPOINT}", f"decoder-{CHECKPOINT}", f"joiner-{CHECKPOINT}")
""" The files of the archive the spotter needs, kept in `MODEL`. """
WORD_START: str = chr(0x2581)
""" The mark SentencePiece puts on a token that starts a word, written `_` in `PRONUNCIATIONS`. """
PRONUNCIATIONS: tuple[str, ...] = (
	"_HE Y _C LA I RE", "_HE Y _C LA IR", "_HE Y _C LA RE", "_HA Y _C LA IR",
	"_HE _C LE R", "_E H _C LE R", "_A Y _C LE R", "_A _C LE R", "_A _C LA IR", "_HE _C LA IR",
)
""" "Hey Claire" in the model's tokens, as English and French speakers say it: a French "Hé Claire" sounds like "a cler" to it.
The config's `wake_keywords` replace them when it gives any.
"""


# Functions
def spot_wake(
	frames: Iterator[Audio], woke: Callable[[], None], keywords: tuple[str, ...] = (), told: Callable[[list[str]], None] | None = None,
) -> Iterator[Audio]:
	""" The frames passed on as they come, `woke` called as soon as one ends the wake phrase, before the sentence does.

	The spotter listens for `keywords`, the pronunciations of the config, else for `PRONUNCIATIONS`,
	and `told` gets what is wrong with them.
	"""
	spotter, problems = load_spotter(keywords)
	for problem in problems:
		LOG.warning("%s", problem)
	if problems and told:
		told(problems)

	stream = spotter.create_stream()
	for frame in frames:
		stream.accept_waveform(RATE, frame)
		while spotter.is_ready(stream):
			spotter.decode_stream(stream)
			if spotter.get_result(stream):
				spotter.reset_stream(stream)
				woke()
		yield frame


def load_spotter(keywords: tuple[str, ...] = ()) -> tuple[sherpa_onnx.KeywordSpotter, list[str]]:
	""" The spotter of `keywords`, else of `PRONUNCIATIONS`, its model downloaded on the first call (18 MB, of which 5 MB are kept),
	and what is wrong with the keywords left out.
	"""
	if not all((MODEL / name).exists() for name in FILES):
		download_model()
	vocabulary = {line.split()[0] for line in (MODEL / "tokens.txt").read_text(encoding="utf-8").splitlines() if line.strip()}
	lines, problems = keyword_lines(keywords or PRONUNCIATIONS, vocabulary)
	if not lines:
		lines, _ = keyword_lines(PRONUNCIATIONS, vocabulary)
		problems.append("None of the wake keywords is left, so the spotter listens for \"Hey Claire\"")
	file = MODEL / "keywords.txt"
	file.write_text("\n".join(lines), encoding="utf-8")
	spotter = sherpa_onnx.KeywordSpotter(
		tokens=str(MODEL / "tokens.txt"), encoder=str(MODEL / f"encoder-{CHECKPOINT}"), decoder=str(MODEL / f"decoder-{CHECKPOINT}"),
		joiner=str(MODEL / f"joiner-{CHECKPOINT}"), keywords_file=str(file), num_threads=1,
	)
	return spotter, problems


def keyword_lines(pronunciations: tuple[str, ...], vocabulary: set[str]) -> tuple[list[str], list[str]]:
	""" The lines of the spotter's `keywords.txt` for `pronunciations`, each `_` made the mark of a word start,
	and why each pronunciation holding a token the model lacks is left out.

	>>> lines, problems = keyword_lines(("_HE Y", "_HE ZZ"), {WORD_START + "HE", "Y"})
	>>> [line.replace(WORD_START, "_") for line in lines], problems
	(['_HE Y'], ['The wake keyword "_HE ZZ" is left out: the spotter has no token ZZ'])
	"""
	lines: list[str] = []
	problems: list[str] = []
	for pronunciation in pronunciations:
		tokens = pronunciation.replace("_", WORD_START).split()
		if unknown := [token for token in tokens if token not in vocabulary]:
			token = unknown[0].replace(WORD_START, "_")
			problems.append(f"The wake keyword \"{pronunciation}\" is left out: the spotter has no token {token}")
		elif tokens:
			lines.append(" ".join(tokens))
	return lines, problems


def download_model() -> None:
	MODEL.mkdir(parents=True, exist_ok=True)
	with urllib.request.urlopen(MODEL_URL) as response, tarfile.open(fileobj=io.BytesIO(response.read()), mode="r:bz2") as archive:
		for member in archive.getmembers():
			name = Path(member.name).name
			if name in FILES and (file := archive.extractfile(member)):
				(MODEL / name).write_bytes(file.read())

