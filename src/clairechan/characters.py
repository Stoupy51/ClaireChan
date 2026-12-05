""" Her character: a data folder `characters/<id>/` whose `character.toml` gives her name, her skin, her chimes, her voice,
her personality and how she is woken, all at once. Each config key left empty takes the character's value.

.. code-block:: toml

	format = 1
	name = "Claire"                 # her name, shown and spoken, which her wake phrase derives from
	author = "Stoupy51"
	license = "..."                 # required, shown in the menu
	skin = "claire"                 # the id of a skin
	sounds = "bells"                # the id of a pack of chimes

	[voice]
	engine = "aivisspeech"
	style = 1431611904
	language = "ja"

	[personality]
	intro = ""                      # who she is, after the line that gives her name to the session
	tone = ""                       # how she speaks, after the app's rules in the session's system prompt

	[ear]
	variants = "clair|clare"        # how Whisper writes her name, besides the name itself
	wake = ""                       # a whole wake regex, in place of the one derived from the name
	keywords = ["_HE Y _C LA I RE"] # the wake spotter's pronunciations, in its tokens
"""
# Imports
import re
from dataclasses import dataclass, field

from stouputils.typing import JsonDict

from clairechan import modules

# Constants
DEFAULT: str = "claire"
""" The character ClaireChan ships, and the one she is when the one asked for is missing or broken. """
WAKE_WORDS: str = "hey|hé|he|eh|et|dis|ok|okay"
""" What Whisper writes of the call before her name, in English and French. """


# Classes
@dataclass(frozen=True)
class Character:
	""" A character that reads: her name and license, and the values the config's empty keys take. """
	id: str
	name: str
	license: str
	skin: str = ""
	sounds: str = ""
	voice_engine: str = ""
	voice_style: int = 0
	voice_language: str = "ja"
	intro: str = ""
	tone: str = ""
	wake_variants: str = ""
	wake: str = ""
	wake_keywords: tuple[str, ...] = field(default_factory=tuple[str, ...])

	def layered(self, values: JsonDict) -> JsonDict:
		""" The config's `values`, the character's in place of those left empty, and the wake phrase derived from the name.
		A name of the user's own keeps none of the character's ways of waking her, which are those of the character's name.

		>>> claire = Character("claire", "Claire", "MIT", skin="claire", voice_style=7, wake_variants="clair")
		>>> empty = {"name": "", "skin": "", "voice_style": 0, "wake": "", "wake_variants": "", "sounds": "mine"}
		>>> layered = claire.layered(empty)
		>>> layered["name"], layered["skin"], layered["voice_style"], layered["sounds"], layered["wake_variants"]
		('Claire', 'claire', 7, 'mine', 'clair')
		>>> claire.layered(empty | {"name": "Ana"})["wake"] == wake_pattern("Ana")
		True
		"""
		layered = dict(values)
		for key in ("name", "skin", "sounds", "voice_engine", "voice_style", "voice_language"):
			if not layered.get(key):
				layered[key] = getattr(self, key)
		own_name = bool(values.get("name"))
		layered["wake_keywords"] = values.get("wake_keywords") or (() if own_name else self.wake_keywords)
		layered["intro"], layered["tone"] = self.intro, self.tone
		layered["wake_variants"] = values.get("wake_variants") or ("" if own_name else self.wake_variants)
		if not values.get("wake"):
			derived = wake_pattern(layered["name"], layered["wake_variants"])
			layered["wake"] = self.wake if self.wake and not own_name else derived
		return layered


# Functions
def wake_pattern(name: str, variants: str = "") -> str:
	""" The wake regex of a name: one of `WAKE_WORDS`, the name or one of its `variants`, then the request, its first group.

	>>> pattern = re.compile(wake_pattern("Claire", "clair|clare"), re.IGNORECASE)
	>>> pattern.match("Hé Clair, quelle heure est-il ?").group(1), pattern.match("Hey Claire.").group(1), pattern.match("Claire")
	('quelle heure est-il ?', '', None)
	>>> re.match(wake_pattern("Ana"), "ok ana, la météo").group(1), re.match(wake_pattern("Ana"), "ok anatole")
	('la météo', None)
	"""
	names = dict.fromkeys(part.strip() for part in [re.escape(name.casefold()), *variants.split("|")] if part.strip())
	return rf"^\W*(?:{WAKE_WORDS})\W+(?:{'|'.join(names)})\b[\s,.!?]*(.*)"


def spelling(name: str) -> str:
	""" What Whisper is told before each sentence, so that it writes her name this way.

	>>> spelling("Claire")
	'Hey Claire, question.'
	"""
	return f"Hey {name}, question."


def read(folder: modules.Folder) -> Character:
	""" The character of a data folder.

	Raises:
		ValueError: It gives no license or no name, or a table of the wrong shape.
	"""
	manifest = folder.manifest
	license = modules.licensed(folder)
	name = str(manifest.get("name") or "").strip()
	if not name:
		raise ValueError("its character.toml gives no name")
	voice, personality, ear = (table(manifest, key) for key in ("voice", "personality", "ear"))
	keywords: list[object] = ear.get("keywords") or []
	return Character(
		folder.id, name, license, str(manifest.get("skin") or ""), str(manifest.get("sounds") or ""),
		str(voice.get("engine") or ""), int(voice.get("style") or 0), str(voice.get("language") or "ja"),
		str(personality.get("intro") or ""), str(personality.get("tone") or ""),
		str(ear.get("variants") or ""), str(ear.get("wake") or ""), tuple(str(keyword) for keyword in keywords),
	)


def table(manifest: JsonDict, key: str) -> JsonDict:
	""" The table `key` of a manifest, empty when it has none.

	Raises:
		ValueError: It is not a table.
	"""
	value: object = manifest.get(key) or {}
	if not isinstance(value, dict):
		raise ValueError(f"its {key} is not a table")
	return dict(value)  # pyright: ignore[reportUnknownArgumentType]


def load(id: str) -> Character:
	""" The character called `id`, or the default one, with a problem told, when it is missing or broken. """
	return modules.chosen("characters", id, DEFAULT, read)


def available() -> list[tuple[str, str]]:
	""" The characters found, by id, with the name the menu shows, those that do not read left out. """
	return [(id, character.name) for id, character in modules.readable("characters", read).items()]

