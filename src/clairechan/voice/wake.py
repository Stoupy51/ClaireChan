""" The wake phrase spotted in the sound by a small model, so that a computer without an NVIDIA GPU runs Whisper only after it.

Picovoice has no free offer, and the openWakeWord "hey claude" model exists in English only, hence sherpa-onnx's spotter.
"""
# Imports
import io
import logging
import struct
import tarfile
import unicodedata
import urllib.request
from collections.abc import Callable, Iterator
from pathlib import Path

import sherpa_onnx

from clairechan.paths import APP_DATA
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
BPE: str = "bpe.model"
""" The SentencePiece model of its tokens, kept too: their scores spell the name of another character in them. """
DEFAULT_NAME: str = "Claire"
""" The name `PRONUNCIATIONS` spell, measured with the bench, which a derived pronunciation never replaces. """
CALLS: tuple[str, ...] = ("HEY", "HE", "OKAY")
""" The calls before her name in a derived pronunciation: "hey", a French "hé" that the model hears as "he", and "ok". """
LONGEST_PIECE: int = 16
""" Letters of the longest token, beyond which no token is looked for. """
WORD_START: str = chr(0x2581)
""" The mark SentencePiece puts on a token that starts a word, written `_` in `PRONUNCIATIONS`. """
PRONUNCIATIONS: tuple[str, ...] = (
	"_HE Y _C LA I RE", "_HE Y _C LA IR", "_HE Y _C LA RE", "_HA Y _C LA IR",
	"_HE _C LE R", "_E H _C LE R", "_A Y _C LE R", "_A _C LE R", "_A _C LA IR", "_HE _C LA IR",
)
""" "Hey Claire" in the model's tokens, as English and French speakers say it: a French "Hé Claire" sounds like "a cler" to it.
The config's `wake_keywords` replace them when it gives any, and a character of another name without keywords
gets pronunciations derived from its name (`name_pronunciations`).
"""


# Functions
def spot_wake(
	frames: Iterator[Audio], woke: Callable[[], None], keywords: tuple[str, ...] = (), told: Callable[[list[str]], None] | None = None,
	name: str = DEFAULT_NAME, variants: str = "",
) -> Iterator[Audio]:
	""" The frames passed on as they come, `woke` called as soon as one ends the wake phrase, before the sentence does.

	The spotter listens for `keywords`, the pronunciations of the config, else for those of her `name` and its `variants`,
	and `told` gets what is wrong with them.
	"""
	spotter, problems = load_spotter(keywords, name, variants)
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


def load_spotter(
	keywords: tuple[str, ...] = (), name: str = DEFAULT_NAME, variants: str = "",
) -> tuple[sherpa_onnx.KeywordSpotter, list[str]]:
	""" The spotter of `keywords`, else of the pronunciations of `name` and its `variants`, `PRONUNCIATIONS` for Claire's,
	its model downloaded on the first call (18 MB, of which 5 MB are kept), and what is wrong with the keywords left out.
	"""
	deriving = not keywords and name.casefold() != DEFAULT_NAME.casefold()
	if not all((MODEL / file).exists() for file in (*FILES, *([BPE] if deriving else []))):
		download_model()
	if deriving:
		keywords = name_pronunciations(name, variants, pieces((MODEL / BPE).read_bytes()))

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


def name_pronunciations(name: str, variants: str, scores: dict[str, float]) -> tuple[str, ...]:
	""" "Hey" and the other `CALLS` before her name or one of its `variants`, in the model's tokens, `_` marking a word start,
	as `sherpa-onnx`'s text2token would write them. A spelling with a letter no token holds is left out.

	>>> scores = {"\u2581HE": -5.0, "Y": -4.5, "\u2581AN": -6.0, "A": -4.7, "\u2581A": -3.9, "N": -4.1, "\u2581OKAY": -8.0}
	>>> name_pronunciations("Ana", "anna|ånå|zoë", scores)[:4]
	('_HE Y _AN A', '_HE Y _AN N A', '_HE _AN A', '_HE _AN N A')
	"""
	spellings = dict.fromkeys(spelled for form in (name, *variants.split("|")) if (spelled := plain(form)))
	found = (encoded(f"{call} {spelled}", scores) for call in CALLS for spelled in spellings)
	return tuple(dict.fromkeys(" ".join(tokens).replace(WORD_START, "_") for tokens in found if tokens))


def plain(text: str) -> str:
	""" `text` in the capital letters without accents the model's tokens are made of, empty when it has other letters.

	>>> plain("Clère"), plain("O'Neil"), plain("Zoë"), plain("Ña-ña"), plain("クレア")
	('CLERE', "O'NEIL", 'ZOE', 'NA NA', '')
	"""
	letters = "".join(letter for letter in unicodedata.normalize("NFKD", text) if not unicodedata.combining(letter))
	words = letters.upper().replace("-", " ").split()
	spelled = " ".join(words)
	return spelled if words and all(letter.isascii() and (letter.isalpha() or letter in " '") for letter in spelled) else ""


def encoded(text: str, scores: dict[str, float]) -> list[str]:
	""" The tokens of `text` whose scores add up the most, as SentencePiece's unigram model splits it, empty when it cannot be.

	>>> encoded("HEY SIRI", {"\u2581HE": -5.3, "Y": -4.5, "\u2581S": -5.0, "I": -5.2, "RI": -5.5, "\u2581SI": -11.0})
	['\u2581HE', 'Y', '\u2581S', 'I', 'RI']
	"""
	text = WORD_START + WORD_START.join(text.split())
	best: list[tuple[float, int] | None] = [(0.0, 0), *[None] * len(text)]
	for end in range(1, len(text) + 1):
		for start in range(max(0, end - LONGEST_PIECE), end):
			before, piece = best[start], text[start:end]
			if before and piece in scores and ((now := best[end]) is None or before[0] + scores[piece] > now[0]):
				best[end] = (before[0] + scores[piece], start)
	tokens: list[str] = []
	end = len(text)
	while end:
		if (step := best[end]) is None:
			return []
		tokens.append(text[step[1]:end])
		end = step[1]
	return tokens[::-1]


def pieces(model: bytes) -> dict[str, float]:
	r""" The tokens of a SentencePiece model, a `ModelProto` message, with their scores, its control and unknown pieces left out.

	>>> piece = b"\x0a\x03\xe2\x96\x81" + b"\x15" + struct.pack("<f", -2.5)
	>>> pieces(b"\x0a" + bytes([len(piece)]) + piece) == {"\u2581": -2.5}
	True
	"""
	found: dict[str, float] = {}
	for number, value in fields(model):
		if number == 1 and isinstance(value, bytes) and (scored := piece(value)):
			found[scored[0]] = scored[1]
	return found


def piece(message: bytes) -> tuple[str, float] | None:
	""" The text and score of a `SentencePiece` message, None for a control or unknown piece, whose `type` is not 1.
	A piece without a score scores 0, as protocol buffers read a missing float. """
	parts = dict(fields(message))
	text, score, kind = parts.get(1, b""), parts.get(2, b""), parts.get(3, 1)
	if kind != 1 or not isinstance(text, bytes) or not text:
		return None
	value = float(struct.unpack("<f", score)[0]) if isinstance(score, bytes) and len(score) == 4 else 0.0
	return text.decode("utf-8"), value


def fields(message: bytes) -> Iterator[tuple[int, int | bytes]]:
	""" The fields of a protocol buffer message, by number: an integer, or the bytes of anything else.

	Raises:
		ValueError: A field of a wire type it does not read.
	"""
	at = 0
	while at < len(message):
		key, at = varint(message, at)
		match key & 7:
			case 0:
				value, at = varint(message, at)
				yield key >> 3, value
			case 1 | 5 as wire:
				size = 8 if wire == 1 else 4
				yield key >> 3, message[at:at + size]
				at += size
			case 2:
				size, at = varint(message, at)
				yield key >> 3, message[at:at + size]
				at += size
			case wire:
				raise ValueError(f"wire type {wire}")


def varint(message: bytes, at: int) -> tuple[int, int]:
	""" The integer a protocol buffer writes at `at`, and where what follows it starts.

	>>> varint(bytes([0xAC, 0x02]), 0)
	(300, 2)
	"""
	value = shift = 0
	while True:
		byte = message[at]
		at += 1
		value |= (byte & 0x7F) << shift
		shift += 7
		if byte < 0x80:
			return value, at


def download_model() -> None:
	MODEL.mkdir(parents=True, exist_ok=True)
	with urllib.request.urlopen(MODEL_URL) as response, tarfile.open(fileobj=io.BytesIO(response.read()), mode="r:bz2") as archive:
		for member in archive.getmembers():
			name = Path(member.name).name
			if name in (*FILES, BPE) and (file := archive.extractfile(member)):
				(MODEL / name).write_bytes(file.read())

