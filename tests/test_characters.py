""" Characters: the config's layers, the migration of a config written before them, and a name that renames her everywhere. """
# Imports
from pathlib import Path
from typing import cast

import pytest

import clairechan.config
from clairechan import modules
from clairechan.config import DEFAULTS, FORMER_DEFAULTS, Config
from clairechan.services import desktop
from clairechan.session import CLAIRE, SYSTEM_PROMPT, WORKER_PROMPT, opening, worker_prompt
from clairechan.voice.japanese import TRANSLATOR_PROMPT, Translator

# Constants
ANA: str = '''format = 1
name = "Ana"
license = "CC0-1.0"
skin = "plain"
sounds = "clicks"

[voice]
engine = "windows"
style = 7
language = "same"

[personality]
intro = "You are a calm librarian."
tone = "Speak softly."

[ear]
variants = "anna"
keywords = ["_A NA"]
'''


# Functions
def character(id: str, manifest: str) -> None:
	folder = modules.USER_MODULES / "characters" / id
	folder.mkdir(parents=True)
	(folder / "character.toml").write_text(manifest, encoding="utf-8")


@pytest.fixture
def config_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" The user's config in the test's folder, as a fresh install writes it. """
	path = tmp_path / "config.toml"
	path.write_text(DEFAULTS.read_text(encoding="utf-8"), encoding="utf-8")
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", path)
	return path


def test_claire_gives_what_the_config_used_to(config_file: Path) -> None:
	config = Config.load()
	assert (config.character, config.name, config.voice_style, config.voice_engine, config.voice_language) == (
		"claire", "Claire", 1431611904, "aivisspeech", "ja",
	)
	assert (config.skin, config.sounds, config.intro, config.tone) == ("claire", "bells", "", "")
	assert config.wake.pattern == FORMER_DEFAULTS["wake"]
	assert config.wake_keywords[0] == "_HE Y _C LA I RE"
	assert modules.told() == []


def test_a_character_fills_the_empty_keys_and_the_users_keys_win(config_file: Path) -> None:
	character("ana", ANA)
	chosen = config_file.read_text(encoding="utf-8").replace('character = "claire"', 'character = "ana"')
	config_file.write_text(chosen.replace("voice_style = 0", "voice_style = 9"), encoding="utf-8")
	config = Config.load()
	voice = (config.voice_engine, config.voice_language, config.voice_style)
	assert (config.name, config.skin, config.sounds, voice) == ("Ana", "plain", "clicks", ("windows", "same", 9))
	assert (config.intro, config.tone) == ("You are a calm librarian.", "Speak softly.")
	assert config.wake_keywords == ("_A NA",)
	assert config.wake.match("Hey Anna, quelle heure est-il ?")
	assert not config.wake.match("Hey Claire, quelle heure est-il ?")


def test_a_name_of_the_users_own_derives_the_wake_phrase_without_the_characters_variants(config_file: Path) -> None:
	config_file.write_text(config_file.read_text(encoding="utf-8").replace('name = ""', 'name = "Iris"'), encoding="utf-8")
	config = Config.load()
	assert config.name == "Iris"
	assert (woken := config.wake.match("Ok Iris, la météo"))
	assert woken.group(1) == "la météo"
	assert not config.wake.match("Hé clair, la météo")
	assert config.wake_keywords == ()


def test_a_config_written_before_characters_is_kept_aside_and_lets_the_character_speak(config_file: Path) -> None:
	before = config_file.read_text(encoding="utf-8").replace("voice_style = 0", "voice_style = 1431611904")
	before = before.replace('wake = ""', f"wake ='{FORMER_DEFAULTS['wake']}'").replace("volume = 1.0", "volume = 0.4")
	character("ana", ANA)
	config_file.write_text(before.replace('character = "claire"', 'character = "ana"'), encoding="utf-8")
	config = Config.load()
	assert (config.voice_style, config.volume) == (7, 0.4)
	assert config.wake.match("Hey Ana, bonjour")
	saved = config_file.read_text(encoding="utf-8")
	assert "# voice_style = 1431611904  (the character's now)" in saved
	assert "\nvoice_style = 1431611904" not in saved
	assert [path.name for path in config_file.parent.glob("config.toml.bak-*")] != []
	Config.load()
	assert config_file.read_text(encoding="utf-8") == saved


def test_a_character_without_a_name_is_told_and_leaves_her_claire(config_file: Path) -> None:
	character("nobody", ANA.replace('name = "Ana"\n', ""))
	chosen = config_file.read_text(encoding="utf-8").replace('character = "claire"', 'character = "nobody"')
	config_file.write_text(chosen, encoding="utf-8")
	assert Config.load().name == "Claire"
	assert modules.told() == ["The character nobody (user) is left out: its character.toml gives no name"]


def test_the_session_is_told_the_characters_name_and_who_she_is() -> None:
	prompt = SYSTEM_PROMPT.replace(CLAIRE, opening("Ana", "You are a calm librarian."), 1)
	assert prompt.startswith("You are Ana, the voice of ClaireChan")
	assert prompt.splitlines()[1] == "You are a calm librarian."
	assert SYSTEM_PROMPT.replace(CLAIRE, opening("Claire"), 1) == SYSTEM_PROMPT


def test_her_translator_and_her_worker_are_told_her_name() -> None:
	translator = Translator(env=None, name="Ana")
	assert "the lines of Ana, an anime girl" in TRANSLATOR_PROMPT.format(name=translator.name)
	translator.rename("Bea")
	assert (translator.name, translator.process) == ("Bea", None)
	assert worker_prompt("Ana").startswith("You carry out a complicated request for Ana, ")
	assert worker_prompt("Claire") == WORKER_PROMPT


def test_a_desktop_permission_starts_with_her_name() -> None:
	desktop.ELEMENTS["9"] = desktop.Element(cast(desktop.auto.Control, None), "notepad.exe", "Password")
	try:
		reason = desktop.permission("mcp__clairechan__fill", {"element": "9"}, "Ana")
	finally:
		del desktop.ELEMENTS["9"]
	assert reason
	assert reason.startswith("Ana acts on a sensitive element in notepad.exe")

