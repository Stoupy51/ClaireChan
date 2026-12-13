""" Characters: the config's layers, the migration of a config written before them, and a name that renames her everywhere. """
# Imports
import json
import sys
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import pytest

import clairechan.config
from clairechan import modules
from clairechan.app.sessions.stream import StreamSession
from clairechan.config import DEFAULTS, Config
from clairechan.config_file import FORMER_DEFAULTS
from clairechan.voice import japanese
from clairechan.voice.japanese import Translator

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
	assert (config.voice_style, config.wake.pattern) == (FORMER_DEFAULTS["voice_style"], FORMER_DEFAULTS["wake"])
	assert (config.intro, config.tone) == ("", "")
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


def test_a_codex_agent_uses_a_sister_instead_of_a_claude_worker(started_session: Callable[[Config], StreamSession]) -> None:
	started = started_session(replace(Config.load(), agent_model="gpt-6.3-astra"))
	assert "--agents" not in started.options
	assert "child_session with engine=codex and model=gpt-6.3-astra" in started.prompt.read_text(encoding="utf-8")


def test_her_name_and_who_she_is_reach_the_prompts_of_her_session_her_worker_and_her_translator(
	started_session: Callable[[Config], StreamSession], monkeypatch: pytest.MonkeyPatch,
) -> None:
	started = started_session(replace(Config.load(), name="Ana", intro="You are a calm librarian."))
	prompt = started.prompt.read_text(encoding="utf-8")
	assert prompt.startswith("You are Ana, the voice of ClaireChan")
	assert prompt.splitlines()[1] == "You are a calm librarian."
	agents = json.loads(started.options[started.options.index("--agents") + 1])
	assert agents["worker"]["prompt"].startswith("You carry out a complicated request for Ana, ")

	prompts: list[str] = []

	def helper(system_prompt: str) -> list[str]:
		prompts.append(system_prompt)
		return [sys.executable, "-c", "import sys; sys.stdin.read()"]

	monkeypatch.setattr(japanese.stream, "helper", helper)
	translator = Translator(env=None, name="Ana")
	try:
		translator.start()
		translator.rename("Bea")
		translator.start()
	finally:
		translator.close()
	assert "the lines of Ana, an anime girl" in prompts[0]
	assert "the lines of Bea, an anime girl" in prompts[1]

