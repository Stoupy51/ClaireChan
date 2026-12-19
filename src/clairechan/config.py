""" User settings: the defaults shipped next to this module, overridden by the keys set in the user's copy. """
# Imports
import contextlib
import os
import re
import shutil
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Self

import msgspec
from PySide6.QtCore import QStandardPaths

from clairechan.config_file import BUBBLE_HEIGHTS, BUBBLE_WIDTHS, Settings, bounded, migrate
from clairechan.modules import characters
from clairechan.paths import APP_DATA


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
DEFAULTS: Path = Path(__file__).with_name("config.toml")
USER_CONFIG: Path = user_config()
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
SCREENSHOTS: Path = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.PicturesLocation)) / "Screenshots"
""" Where her screenshots go, a folder the session reads without asking. """
FOLLOW_UP_S: float = 8.0
""" How long a lone wake phrase keeps her listening for the command, and her on screen waiting for it. """
TRANSCRIBING_S: float = 20.0
""" How long she waits at most for Whisper to transcribe a sentence, which a GPU another program saturates keeps for minutes:
past it she drops the sentence, and tells it when the push to talk keys held it. """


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
	permission_voice_s: float
	""" Seconds a spoken yes or no answers a permission request once her voice has said it, which then stays open. """
	permission_wait_s: float
	""" Seconds a permission request waits for an answer from when it came, 0 to wait without end. """
	apps: dict[str, str]
	""" What she may do in each application's windows, "read" or "act", by the file name of its program in lower case. """
	prompt: str
	""" The user's additions to the system prompt of the hidden session. """
	model: str
	""" Claude or Codex model of the session. """
	effort: str
	advisor: str
	""" Effort and advisor of a Claude session whose conversation picks none, empty for Claude Code's own and for no advisor. """
	agent_model: str
	""" Default model of sister sessions. """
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
	minecraft_install: str
	""" The game folder of the user's Minecraft, whose options, mods and resource packs the test clients copy, empty for none. """
	minecraft_packs: dict[str, str]
	""" The resource pack of each project folder's name, in `minecraft_install`'s `resourcepacks`, which its test clients load. """

	@property
	def speaks(self) -> bool:
		""" Whether her voice runs: turned on, and not at a volume of zero. """
		return self.voice and self.volume > 0

	@classmethod
	def start(cls) -> tuple[Self, str]:
		""" The settings at start, and the error of the user's file when it does not load: they are then the defaults'. """
		try:
			return cls.load(), ""
		except (ValueError, re.error) as error:
			return cls.load(user=False), f"{type(error).__name__}: {error}"

	@classmethod
	def load(cls, *, user: bool = True) -> Self:
		""" The settings, after copying the defaults to `USER_CONFIG` on the first run so the user has a file to edit.

		Args:
			user: Whether the user's file overrides the defaults.

		Raises:
			ValueError: A key holds a value of the wrong type. The message names the file and the key.
		"""
		values = tomllib.loads(DEFAULTS.read_text(encoding="utf-8"))
		if user:
			if not USER_CONFIG.exists():
				USER_CONFIG.parent.mkdir(parents=True, exist_ok=True)
				shutil.copyfile(DEFAULTS, USER_CONFIG)
			migrate(USER_CONFIG)
			values |= tomllib.loads(USER_CONFIG.read_text(encoding="utf-8"))
		try:
			chosen = msgspec.convert(values, Settings).character.strip()
			file = msgspec.convert(characters.load(chosen).layered(values), Settings)
		except msgspec.ValidationError as error:
			raise ValueError(f"{USER_CONFIG.name}: {error}") from error
		return cls(
			language=None if file.language == "auto" else file.language,
			wake_gate=file.wake_gate,
			character=chosen,
			name=file.name.strip(),
			intro=file.intro,
			tone=file.tone,
			wake=re.compile(file.wake, re.IGNORECASE),
			wake_keywords=tuple(keyword.strip() for keyword in file.wake_keywords if keyword.strip()),
			wake_variants=file.wake_variants,
			glossary=parse_glossary(file.glossary),
			correct_messages=file.correct_messages,
			correct_dictation=file.correct_dictation,
			whisper_model=file.whisper_model.strip() or "auto",
			pause_s=file.pause_s,
			done=re.compile(rf"\W*(?:\b(?:{file.done})|[,.!?;:]\s*(?:{file.done_alone}))\W*$", re.IGNORECASE),
			done_alone=re.compile(rf"\W*(?:{file.done_alone})\W*", re.IGNORECASE),
			done_hints=(file.done_alone.split("|")[0], file.done_alone.split("|")[-1]),
			cancel_alone=re.compile(rf"\W*(?:{file.cancel_alone})\W*", re.IGNORECASE),
			cancel=re.compile(rf"\W*\b(?:{file.cancel})\W*$", re.IGNORECASE),
			allow=re.compile(rf"\W*(?:{file.allow})\W*", re.IGNORECASE),
			deny=re.compile(rf"\W*(?:{file.deny})\W*", re.IGNORECASE),
			permission_voice_s=file.permission_voice_s,
			permission_wait_s=file.permission_wait_s,
			apps={program.lower(): level for program, level in file.apps.items()},
			prompt=file.prompt,
			model=file.model,
			effort=file.effort, advisor=file.advisor,
			agent_model=file.agent_model,
			commit_changes=file.commit_changes,
			update_branch=file.update_branch.strip(),
			update_verify_signatures=file.update_verify_signatures,
			avatar_zoom=file.avatar_zoom,
			text_zoom=file.text_zoom,
			bubble_width=bounded(file.bubble_width, *BUBBLE_WIDTHS),
			bubble_height=bounded(file.bubble_height, *BUBBLE_HEIGHTS),
			typing_speed=file.typing_speed,
			voice=file.voice,
			voice_style=file.voice_style,
			voice_engine=file.voice_engine.strip(),
			voice_language=file.voice_language.strip(),
			volume=file.volume,
			fps=file.fps,
			trusted_folders=tuple(Path(folder) for folder in file.trusted_folders),
			push_to_talk=file.push_to_talk,
			wake_phrase=file.wake_phrase,
			remote_control=file.remote_control,
			rtk=file.rtk,
			meeting_microphones=file.meeting_microphones,
			meeting_speakers=file.meeting_speakers,
			meeting_diarization=file.meeting_diarization,
			close_key=file.close_key,
			click=file.click if file.click in CLICK_CHOICES else CLICK_CHOICES[0],
			skin=file.skin.strip(),
			sounds=file.sounds.strip(),
			modules=file.modules,
				minecraft_install=file.minecraft_install.strip(),
				minecraft_packs=file.minecraft_packs,
		)


def parse_glossary(lines: list[str]) -> dict[str, tuple[str, ...]]:
	""" The terms of the glossary, each with the ways Whisper misheard it, listed after a colon.

	>>> parse_glossary(["Kubernetes: Cubernetis, Kubernetis", "WireGuard", " "])
	{'Kubernetes': ('Cubernetis', 'Kubernetis'), 'WireGuard': ()}
	"""
	terms = (line.partition(":") for line in lines if line.strip())
	return {term.strip(): tuple(heard for heard in map(str.strip, mistakes.split(",")) if heard) for term, _, mistakes in terms}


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

