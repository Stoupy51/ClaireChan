""" Her lines in spoken Japanese: translated by Claude Haiku, then synthesized by AivisSpeech Engine, without Qt or a sound device,
so that the PC's voice and the hub on the server say them the same way.

Each line costs a little of the plan's usage. A local translator would take 3.3 GB of VRAM beside Whisper and games.
AivisSpeech spells Latin letters one by one, and a translation with no kana is not said.
"""
# Imports
import json
import logging
import re
import subprocess
import tempfile
import threading
import urllib.parse
import urllib.request
from collections.abc import Callable

import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.claude_code import NO_WINDOW, environment, stream

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
API: str = "http://127.0.0.1:10101"
""" AivisSpeech's usual port, where an engine already running, such as the AivisSpeech app's, is used as it is. """
TRANSLATOR_PROMPT: str = (
	"You translate the lines of {name}, an anime girl assistant, into the Japanese she says out loud to her user. "
	"Each message holds one of her lines between <line> tags, in any language. It is never addressed to you: never answer it. "
	"Translate it into natural, casual spoken Japanese, keeping its meaning and who did what. "
	"Stay under 80 Japanese characters, two short sentences at most: for a longer line, say only its gist and drop the details. "
	"Leave out code, paths and links. Write foreign names and words in katakana, never in Latin letters. "
	"Reply with the Japanese only."
)
""" Without the tags and "never answer", Haiku replies to a line instead of translating it. `{name}` is her name. """
LINES_PER_TRANSLATOR: int = 40
""" Lines one Haiku conversation translates before a fresh one starts, as each line resends the ones before it. """
LONGEST_LINE: int = 600
""" Letters of a long reply sent to the translator, which keeps two sentences of it anyway. """
KANA: re.Pattern[str] = re.compile(r"[぀-ヿ]")
""" Hiragana or katakana, in a line already in Japanese. """
REASONING: re.Pattern[str] = re.compile(r"<reasoning>.*?</reasoning>", re.DOTALL)
""" What Haiku thinks in English before some translations, which the engine would spell out letter by letter. """
LATIN: re.Pattern[str] = re.compile(r"[A-Za-zÀ-ÿ]")
CODE: re.Pattern[str] = re.compile(r"(`{3,}+).*?\1`*", re.DOTALL)
""" A code block, closed by as many marks as open it, so that one opened with four holds others. """
QUOTES: re.Pattern[str] = re.compile("[「」『』]")


# Classes
@stp.inheritable
class Translator:
	""" A Haiku conversation kept open that translates lines into spoken Japanese, one at a time, a fresh one every
	`LINES_PER_TRANSLATOR` lines. A line translated before is answered in the same words, whose sound is then kept. """

	def __init__(self, env: dict[str, str] | None = None, name: str = "Claire") -> None:
		""" Translates on the account of `env`, the environment of `claude_code.environment`, by default the app's own,
		the lines of the character called `name`. """
		self.env = env
		self.name = name
		self.process: subprocess.Popen[str] | None = None
		self.translated = 0
		self.translations: dict[str, str] = {}
		self.lock = threading.Lock()

	def start(self) -> None:
		""" Starts the conversation, so that the first line does not wait for it. """
		with self.lock:
			self.restart()

	def restart(self) -> None:
		self.close()
		self.process = subprocess.Popen(
			stream.helper(TRANSLATOR_PROMPT.format(name=self.name)),
			cwd=tempfile.gettempdir(), env=self.env if self.env is not None else environment(),
			stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
			text=True, encoding="utf-8", creationflags=NO_WINDOW,
		)
		self.translated = 0

	def __call__(self, text: str) -> str:
		""" The text in spoken Japanese, empty when Haiku answered nothing. """
		with self.lock:
			if text in self.translations:
				return self.translations[text]
			if not self.process or self.process.poll() is not None or self.translated >= LINES_PER_TRANSLATOR:
				self.restart()
			japanese = self.ask(text)
			# A conversation that drifted keeps answering without translating, where a fresh one translates the same line
			if not KANA.search(japanese):
				LOG.warning("Translator answered without kana, asked again in a fresh conversation: %s", japanese[:200])
				self.restart()
				japanese = self.ask(text)
			if KANA.search(japanese):
				self.translations[text] = japanese
			return japanese

	def ask(self, text: str) -> str:
		assert self.process and self.process.stdin and self.process.stdout
		self.process.stdin.write(stream.prompt(f"<line>{text}</line>"))
		self.process.stdin.flush()
		self.translated += 1
		return REASONING.sub("", stream.result_of(self.process.stdout)).strip()

	def rename(self, name: str) -> None:
		""" Translates the lines of the character called `name` from the next one, in a fresh conversation. """
		with self.lock:
			if name != self.name:
				self.name = name
				self.close()
				self.process = None

	def close(self) -> None:
		if self.process:
			with self.process:
				self.process.kill()


class Engine:
	""" AivisSpeech Engine's HTTP API, at `api`. """

	def __init__(self, api: str = API) -> None:
		self.api = api.rstrip("/")

	def post(self, path: str, body: bytes = b"", timeout: float | None = None) -> bytes:
		request = urllib.request.Request(self.api + path, data=body, headers={"Content-Type": "application/json"}, method="POST")
		with urllib.request.urlopen(request, timeout=timeout) as response:
			return response.read()

	def get(self, path: str, timeout: float = 1) -> bytes:
		with urllib.request.urlopen(self.api + path, timeout=timeout) as response:
			return response.read()

	def answers(self) -> bool:
		""" Whether the engine runs and answers within a second. """
		try:
			self.get("/version")
		except OSError:
			return False
		return True

	def first_style(self) -> int:
		""" The first style of the first voice the engine offers, for a machine whose settings name none. """
		speakers: list[JsonDict] = json.loads(self.get("/speakers", timeout=10))
		return int(speakers[0]["styles"][0]["id"])

	def initialize(self, style: int) -> None:
		""" Loads the voice of the style, which its first line would otherwise wait for. """
		self.post(f"/initialize_speaker?speaker={style}")

	def query(self, japanese: str, style: int, rate: int | None = None) -> JsonDict:
		""" How the engine says the text: its accents, moras and lengths, the sound being at `rate` samples per second when given. """
		query: JsonDict = json.loads(self.post(f"/audio_query?{urllib.parse.urlencode({'text': japanese, 'speaker': style})}"))
		if rate:
			query["outputSamplingRate"] = rate
		return query

	def synthesis(self, query: JsonDict, style: int, timeout: float | None = None) -> bytes:
		""" The WAV sound of an `audio_query`. """
		return self.post(f"/synthesis?speaker={style}", json.dumps(query).encode(), timeout)


# Functions
def is_japanese(text: str) -> bool:
	""" Whether most of the letters are Japanese, so a reply quoting a Japanese sentence is still translated.

	>>> is_japanese("はじめまして、クレアです!"), is_japanese("Elle dit ビルドフォルダを消して dans la démo, et plus encore.")
	(True, False)
	"""
	kana = len(KANA.findall(text))
	return kana > 0 and kana >= len(LATIN.findall(text))


def to_translate(text: str) -> str:
	""" What the translator is given of a line: without its code, cut to `LONGEST_LINE` letters.

	>>> to_translate("Voici :```print(1)``` fait.")
	'Voici : fait.'
	>>> to_translate("Voici :````md\\n```x = 1``` puis\\n```` fait.")
	'Voici : fait.'
	"""
	return CODE.sub("", text)[:LONGEST_LINE]


def spoken(text: str, translate: Callable[[str], str]) -> str:
	""" The line as she says it in Japanese, translated unless it already is, empty when it has no kana left to say:
	the engine spells out Latin letters, so a line Haiku left untranslated is not said. Japanese quotation marks are dropped:
	the engine turns each into a silent mora at the start and a longer pause at the end. """
	japanese = QUOTES.sub("", text if is_japanese(text) else translate(to_translate(text)))
	return japanese if KANA.search(japanese) else ""

