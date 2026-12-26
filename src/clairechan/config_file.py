""" The shape of `config.toml`, whose comments say what each key does: the file as `Config.load` reads it, the defaults
of `config.toml` next to this module and her character's values layered over it. A file written before characters is migrated here. """
# Imports
import datetime
import re
import shutil
import tomllib
from pathlib import Path

import msgspec

# Constants
FORMER_DEFAULTS: dict[str, object] = {
	"voice_style": 1431611904,
	"wake": r"^\W*(?:hey|hé|he|eh|et|dis|ok|okay)\W+(?:claire|clair|clare|clerc|clère|clear)\b[\s,.!?]*(.*)",
}
""" Keys whose default a character now gives, with the value they had in the config before characters. """
BUBBLE_WIDTHS: tuple[int, int] = (200, 4000)
""" Bounds of `bubble_width`: narrower, a line would hold a word or two. """
BUBBLE_HEIGHTS: tuple[int, int] = (60, 3000)
""" Bounds of `bubble_height`: lower, it would show a line or two. """
LIST: str = r"""\s*\[(?:"[^"\n]*"|'[^'\n]*'|#.*|[^\]"'#])*\].*"""
""" A list of the config as a regex, over one line or several, up to its bracket that no string nor comment holds. """


# Classes
class Settings(msgspec.Struct, frozen=True, kw_only=True):
	""" Every key of the config, which the defaults of `config.toml` give a value when the user's file does not. """
	language: str
	wake_gate: bool
	character: str
	name: str
	intro: str = ""
	""" Not a key of the file: her character gives it, layered over the file by `Config.load`. """
	tone: str = ""
	wake: str
	wake_keywords: tuple[str, ...]
	wake_variants: str
	glossary: list[str]
	correct_messages: bool
	correct_dictation: bool
	whisper_model: str
	pause_s: float
	done: str
	done_alone: str
	cancel: str
	cancel_alone: str
	allow: str
	deny: str
	permission_voice_s: float
	permission_wait_s: float
	apps: dict[str, str]
	prompt: str
	model: str
	effort: str
	agent_model: str
	commit_changes: bool
	update_branch: str
	update_verify_signatures: bool
	avatar_zoom: float
	text_zoom: float
	bubble_width: float
	bubble_height: float
	typing_speed: float
	voice: bool
	voice_style: int
	voice_engine: str
	voice_language: str
	volume: float
	fps: str
	trusted_folders: tuple[str, ...]
	push_to_talk: tuple[int, ...]
	wake_phrase: bool
	remote_control: bool
	rtk: bool
	meeting_microphones: tuple[str, ...]
	meeting_speakers: tuple[str, ...]
	meeting_diarization: bool
	close_key: tuple[int, ...]
	click: str
	skin: str
	sounds: str
	modules: tuple[str, ...]
	minecraft_install: str
	minecraft_packs: dict[str, str]


# Functions
def bounded(value: float, low: int, high: int) -> int:
	""" `value` rounded to a whole number between `low` and `high`, for a config key the user may set out of its range.

	>>> bounded(0, 200, 4000), bounded(450.6, 200, 4000), bounded(100000, 200, 4000)
	(200, 451, 4000)
	"""
	return max(low, min(high, round(value)))


def with_key(text: str, key: str, value: str) -> str:
	""" The text of a config with `key` set to `value`, a TOML literal, added before its tables when it lacks the key.

	>>> with_key('click = [\\n\\t"a]",\\n]  # Mine\\n', "click", '"close"')
	'click = "close"\\n'
	>>> with_key('fps = "60"\\n\\n[apps]\\n', "click", '"close"')
	'fps = "60"\\n\\nclick = "close"\\n\\n[apps]\\n'
	"""
	setting = f"{key} = {value}"
	text, replaced = re.subn(rf"^{key}\s*=(?:{LIST}|.*)$", lambda _found: setting, text, flags=re.MULTILINE)
	if replaced:
		return text
	keys, *tables = re.split(r"^(?=\[)", text, maxsplit=1, flags=re.MULTILINE)
	return "\n".join([f"{keys.rstrip()}\n\n{setting}\n", *tables])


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

