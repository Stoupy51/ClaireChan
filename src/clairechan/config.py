""" User settings: the defaults shipped next to this module, overridden by the keys set in the user's copy. """
# Imports
import contextlib
import datetime
import os
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Self

from PySide6.QtCore import QStandardPaths


def user_config() -> Path:
	""" The user's config: the file `CLAIRECHAN_CONFIG` names, else `config.toml` in `APP_DATA`.
	On Windows the variable is also read from the registry, since the launcher started before `setx` set it passes its own environment
	to every app it starts again.
	"""
	path = os.environ.get("CLAIRECHAN_CONFIG")
	if not path and sys.platform == "win32":
		import winreg

		with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
			path = str(winreg.QueryValueEx(key, "CLAIRECHAN_CONFIG")[0])
	return Path(path) if path else APP_DATA / "config.toml"


# Constants
ROOT: Path = Path(__file__).resolve().parents[2]
""" The ClaireChan repository, which the app runs from, or the folder above the package when it is installed as a dependency. """
CLONE: bool = (ROOT / ".git").exists()
""" Whether the app runs from a git clone, which it then updates and where it puts aside a change that broke it. """
APP_DATA: Path = Path(os.environ.get("APPDATA") or Path.home() / ".local" / "share") / "ClaireChan"
""" Her files: `%APPDATA%\\ClaireChan` on Windows, `~/.local/share/ClaireChan` on the server. """
DEFAULTS: Path = Path(__file__).with_name("config.toml")
USER_CONFIG: Path = user_config()
FORMER_DEFAULTS: dict[str, object] = {
	"voice_style": 1431611904,
	"wake": r"^\W*(?:hey|hé|he|eh|et|dis|ok|okay)\W+(?:claire|clair|clare|clerc|clère|clear)\b[\s,.!?]*(.*)",
}
""" Keys whose default a character now gives, with the value they had in the config before characters. """
FPS_CHOICES: tuple[str, ...] = ("VSync", "10", "20", "24", "30", "48", "60", "75", "90", "120", "180", "240", "360", "1000")
""" Frame rates of her windows, from the screen's own refresh rate to 1000 per second, as the tray's slider lists them. """
ZOOM_CHOICES: tuple[float, ...] = (0.5, 0.75, 1.0, 1.25, 1.5, 2.0)
""" Sizes of her avatar the tray's slider lists. """
BUBBLE_WIDTH_CHOICES: tuple[int, ...] = (300, 400, 500, 600, 800, 1000)
""" Widths of her bubble, in pixels, the tray's slider lists. """
BUBBLE_HEIGHT_CHOICES: tuple[int, ...] = (120, 210, 300, 450, 600, 800)
""" Heights of her bubble's text, in pixels, the tray's slider lists. """
CLICK_CHOICES: tuple[str, ...] = ("conversations", "agent_usage", "conversation_usage", "close")
""" What a click on her or on her pill does, as the tray lists it: the first when the config holds another. """
BUBBLE_WIDTHS: tuple[int, int] = (200, 4000)
""" Bounds of `bubble_width`: narrower, a line would hold a word or two. """
BUBBLE_HEIGHTS: tuple[int, int] = (60, 3000)
""" Bounds of `bubble_height`: lower, it would show a line or two. """
LOG_FILE: Path = APP_DATA / "clairechan.log"
CRASH_FILE: Path = APP_DATA / "crash.log"
""" Where a crash in native code writes the stack of each thread, which `LOG_FILE` cannot catch. """
SCREENSHOTS: Path = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)) / "Screenshots"
""" Where her screenshots go, a folder the session reads without asking. """
FOLLOW_UP_S: float = 8.0
""" How long a lone wake phrase keeps her listening for the command, and her on screen waiting for it. """
TRANSCRIBING_S: float = 20.0
""" How long she waits at most for Whisper to transcribe a sentence, which a GPU another program saturates keeps for minutes:
past it she drops the sentence, and tells it when the push to talk keys held it. """
CAPTURES: Path = APP_DATA / "captures"
""" Where she draws the windows she looks at, a folder the session reads without asking. """


# Classes
@dataclass(frozen=True)
class Config:
	language: str | None
	""" Whisper language code, None to detect it on each sentence. """
	wake_gate: bool
	""" Whisper hears only what follows a wake phrase the small model spotted, as it always does without an NVIDIA GPU. """
	character: str
	""" The id of her character, whose values the empty keys take. """
	name: str
	""" Her name, shown and given to her sessions. """
	intro: str
	""" Who she is, from her character, after the line that gives her name to a session. """
	tone: str
	""" How she speaks, from her character, added to a session's system prompt. """
	wake: re.Pattern[str]
	wake_keywords: tuple[str, ...]
	""" The pronunciations of the wake phrase the small model spots, in its tokens, empty for those of her name. """
	wake_variants: str
	""" How Whisper writes her name besides the name itself, which the small model is told too when it derives the pronunciations. """
	glossary: dict[str, tuple[str, ...]]
	""" The user's own words, each with the ways Whisper misheard it. """
	correct_messages: bool
	""" Whether Claude Haiku corrects the words Whisper misheard in a request before it is sent to her, experimental. """
	correct_dictation: bool
	""" Whether it corrects them in a dictation before it is typed into the focused window, experimental. """
	whisper_model: str
	""" Whisper's model as faster-whisper names it, "auto" for the one that suits the PC. """
	pause_s: float
	""" Silence after which a spoken request is sent. """
	done: re.Pattern[str]
	""" Last words that send a spoken request at once, with the punctuation around them. """
	done_alone: re.Pattern[str]
	""" Words that send a spoken request when they make a sentence of their own, after a pause. """
	done_hints: tuple[str, str]
	""" The words of `done_alone` she tells the user to say, in English then in French: its first and its last. """
	cancel: re.Pattern[str]
	""" Last words that drop a spoken request, with the punctuation around them. """
	cancel_alone: re.Pattern[str]
	""" Words that drop a spoken request when they make a sentence of their own. """
	allow: re.Pattern[str]
	""" Whole sentences that allow a permission request she asks about. """
	deny: re.Pattern[str]
	""" Whole sentences that refuse it. """
	apps: dict[str, str]
	""" What she may do in each application's windows, "read" or "act", by the file name of its program in lower case. """
	prompt: str
	""" The user's additions to the system prompt of the hidden session. """
	model: str
	""" Model of the hidden session, as `claude --model` takes it. """
	agent_model: str
	""" Model of the agent the session hands complicated requests to. """
	commit_changes: bool
	""" Whether the session commits its changes to the app's code itself, rather than leaving them for the user to review. """
	update_branch: str
	""" The git branch she follows to update herself, empty to follow none. """
	update_verify_signatures: bool
	""" Whether she applies only commits whose signature git verifies with the keys of this PC. """
	avatar_zoom: float
	""" Size of Claire and her pill, 1 for their default size. """
	text_zoom: float
	""" Size of her speech bubble and its text, 1 for their default size. """
	bubble_width: int
	""" Pixels her bubble reaches left of her, its tail included, before `text_zoom`. """
	bubble_height: int
	""" Pixels of text her bubble shows before scrolling, before `text_zoom`. """
	typing_speed: float
	""" Letters per second her bubble types a short text at. """
	voice: bool
	""" Whether she says her replies aloud, in Japanese. """
	voice_style: int
	voice_engine: str
	""" The engine she speaks with, by its name in `voice.engines`, empty for the default one. """
	voice_language: str
	""" "ja" to say her lines in Japanese, "same" to say them as they are written. """
	""" The AivisSpeech voice she says them in, by its style id. """
	volume: float
	""" How loud her voice is, from 0 to 1. """
	fps: str
	""" Frame rate of her windows, one of `FPS_CHOICES`. """
	trusted_folders: tuple[Path, ...]
	""" Folders where she has Claude Code trust a project before starting a child session in it. """
	push_to_talk: tuple[int, ...]
	""" Virtual keys held together to speak to her without the wake phrase, empty for none. """
	wake_phrase: bool
	""" Whether she listens for the wake phrase, which `push_to_talk` keys alone replace when it is false. """
	remote_control: bool
	""" An interactive `claude --remote-control` per conversation in a hidden terminal, instead of a headless Claude Code. """
	rtk: bool
	""" Whether the session's shell commands go through RTK when it is installed, read when a session starts. """
	meeting_microphones: tuple[str, ...]
	""" Parts of the names of the microphones a meeting transcription records, Windows' default one when empty. """
	meeting_speakers: tuple[str, ...]
	""" Parts of the names of the speakers whose sound a meeting transcription records, Windows' default ones when empty. """
	meeting_diarization: bool
	""" Whether a stopped transcription gets an experimental copy naming the voices of the PC's lines. """
	close_key: tuple[int, ...]
	""" Virtual keys pressed together to do what the cross of her bubble does, empty for none. """
	click: str
	""" What a click on her or on her pill does, one of `CLICK_CHOICES`. """
	skin: str
	""" Her skin, by the id of its `skins` folder, empty for the default one. """
	sounds: str
	""" Her chimes, by the id of their `sounds` folder, empty for the default ones. """
	modules: tuple[str, ...]
	""" Packages replacing a part of her, by name, in the order their parts apply, the last winning (`clairechan.parts`). """

	@property
	def speaks(self) -> bool:
		""" Whether her voice runs: turned on, and not at a volume of zero. """
		return self.voice and self.volume > 0

	@classmethod
	def load(cls) -> Self:
		""" The settings, after copying the defaults to `USER_CONFIG` on the first run so the user has a file to edit. """
		if not USER_CONFIG.exists():
			USER_CONFIG.parent.mkdir(parents=True, exist_ok=True)
			shutil.copyfile(DEFAULTS, USER_CONFIG)
		# Characters are data folders found by `modules`, which reads `APP_DATA` from here
		from clairechan import characters

		migrate(USER_CONFIG)
		values = tomllib.loads(DEFAULTS.read_text(encoding="utf-8")) | tomllib.loads(USER_CONFIG.read_text(encoding="utf-8"))
		values = characters.load(str(values["character"]).strip()).layered(values)
		return cls(
			language=None if values["language"] == "auto" else values["language"],
			wake_gate=bool(values["wake_gate"]),
			character=str(values["character"]).strip(),
			name=str(values["name"]).strip(),
			intro=str(values["intro"]),
			tone=str(values["tone"]),
			wake=re.compile(values["wake"], re.IGNORECASE),
			wake_keywords=tuple(str(keyword).strip() for keyword in values["wake_keywords"] if str(keyword).strip()),
			wake_variants=str(values.get("wake_variants") or ""),
			glossary=parse_glossary(values["glossary"]),
			correct_messages=bool(values["correct_messages"]),
			correct_dictation=bool(values["correct_dictation"]),
			whisper_model=str(values["whisper_model"]).strip() or "auto",
			pause_s=float(values["pause_s"]),
			done=re.compile(rf"\W*(?:\b(?:{values['done']})|[,.!?;:]\s*(?:{values['done_alone']}))\W*$", re.IGNORECASE),
			done_alone=re.compile(rf"\W*(?:{values['done_alone']})\W*", re.IGNORECASE),
			done_hints=(values["done_alone"].split("|")[0], values["done_alone"].split("|")[-1]),
			cancel_alone=re.compile(rf"\W*(?:{values['cancel_alone']})\W*", re.IGNORECASE),
			cancel=re.compile(rf"\W*\b(?:{values['cancel']})\W*$", re.IGNORECASE),
			allow=re.compile(rf"\W*(?:{values['allow']})\W*", re.IGNORECASE),
			deny=re.compile(rf"\W*(?:{values['deny']})\W*", re.IGNORECASE),
			apps={program.lower(): level for program, level in values["apps"].items()},
			prompt=values["prompt"],
			model=values["model"],
			agent_model=values["agent_model"],
			commit_changes=values["commit_changes"],
			update_branch=str(values["update_branch"]).strip(),
			update_verify_signatures=bool(values["update_verify_signatures"]),
			avatar_zoom=float(values["avatar_zoom"]),
			text_zoom=float(values["text_zoom"]),
			bubble_width=bounded(values["bubble_width"], *BUBBLE_WIDTHS),
			bubble_height=bounded(values["bubble_height"], *BUBBLE_HEIGHTS),
			typing_speed=float(values["typing_speed"]),
			voice=values["voice"],
			voice_style=int(values["voice_style"]),
			voice_engine=str(values["voice_engine"]).strip(),
			voice_language=str(values["voice_language"]).strip(),
			volume=float(values["volume"]),
			fps=str(values["fps"]),
			trusted_folders=tuple(Path(folder) for folder in values["trusted_folders"]),
			push_to_talk=tuple(int(key) for key in values["push_to_talk"]),
			wake_phrase=bool(values["wake_phrase"]),
			remote_control=bool(values["remote_control"]),
			rtk=bool(values["rtk"]),
			meeting_microphones=tuple(str(name) for name in values["meeting_microphones"]),
			meeting_speakers=tuple(str(name) for name in values["meeting_speakers"]),
			meeting_diarization=bool(values["meeting_diarization"]),
			close_key=tuple(int(key) for key in values["close_key"]),
			click=values["click"] if values["click"] in CLICK_CHOICES else CLICK_CHOICES[0],
			skin=str(values["skin"]).strip(),
			sounds=str(values["sounds"]).strip(),
			modules=tuple(str(name) for name in values["modules"]),
		)


def migrate(path: Path) -> None:
	""" Comments out the keys of a config written before characters whose values were the defaults then, such as Claire's voice,
	so that the character gives them, after keeping a copy of the file beside it.
	"""
	text = path.read_text(encoding="utf-8")
	lines = text.splitlines(keepends=True)
	stale = [index for index, line in enumerate(lines) if former_default(line)]
	if not stale:
		return
	shutil.copyfile(path, path.with_name(f"{path.name}.bak-{datetime.date.today().isoformat()}"))
	for index in stale:
		lines[index] = f"# {lines[index].rstrip()}  (the character's now)\n"
	path.write_text("".join(lines), encoding="utf-8")


def former_default(line: str) -> bool:
	""" Whether a line of the config sets a key to the default it had before characters, which the character now gives.

	>>> former_default("voice_style = 1431611904"), former_default("voice_style = 7"), former_default("# voice_style = 1431611904")
	(True, False, False)
	"""
	try:
		values = tomllib.loads(line)
	except tomllib.TOMLDecodeError:
		return False
	return len(values) == 1 and any(values.get(key) == value for key, value in FORMER_DEFAULTS.items())


def parse_glossary(lines: list[str]) -> dict[str, tuple[str, ...]]:
	""" The terms of the glossary, each with the ways Whisper misheard it, listed after a colon.

	>>> parse_glossary(["Kubernetes: Cubernetis, Kubernetis", "WireGuard", " "])
	{'Kubernetes': ('Cubernetis', 'Kubernetis'), 'WireGuard': ()}
	"""
	terms = (str(line).partition(":") for line in lines if str(line).strip())
	return {term.strip(): tuple(heard for heard in map(str.strip, mistakes.split(",")) if heard) for term, _, mistakes in terms}


def bounded(value: float, low: int, high: int) -> int:
	""" `value` rounded to a whole number between `low` and `high`, for a config key the user may set out of its range.

	>>> bounded(0, 200, 4000), bounded(450.6, 200, 4000), bounded(100000, 200, 4000)
	(200, 451, 4000)
	"""
	return max(low, min(high, round(value)))


def save_setting(key: str, value: str, path: Path = USER_CONFIG) -> None:
	""" Writes `key = value`, a TOML literal, in the user's config, adding it when the file predates it. """
	text, replaced = re.subn(rf"^{key}\s*=.*$", f"{key} = {value}", path.read_text(encoding="utf-8"), flags=re.MULTILINE)
	if not replaced:
		text = f"{text.rstrip()}\n\n{key} = {value}\n"
	path.write_text(text, encoding="utf-8")


def frame_interval_ms(fps: str, refresh_rate: float) -> int:
	""" Milliseconds between two frames at `fps`.

	>>> frame_interval_ms("VSync", 180.0), frame_interval_ms("60", 180.0), frame_interval_ms("1000", 180.0)
	(6, 17, 1)
	"""
	match fps:
		case "VSync":
			return round(1000 / refresh_rate)
		case _:
			return round(1000 / int(fps))

