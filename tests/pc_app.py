""" The fixtures of the PC app, which `conftest.py` loads on Windows only: its windows, her place on screen and her chimes. """
# Imports
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

import clairechan.config
from clairechan.config import DEFAULTS, Config
from clairechan.face import avatar, sounds
from clairechan.face.assistant import Assistant
from clairechan.face.avatar import pill
from clairechan.modules import skins
from clairechan.voice.speech import Voice


# Functions
@pytest.fixture(autouse=True)
def overlay_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" Her place on screen kept in a file of the test: in the user's registry, a test resizing her would move her real place. """
	def settings(_organization: str, application: str) -> QSettings:
		return QSettings(str(tmp_path / f"{application}.ini"), QSettings.Format.IniFormat)

	monkeypatch.setattr(avatar, "QSettings", settings)
	monkeypatch.setattr(pill, "QSettings", settings)


@pytest.fixture(autouse=True)
def ended_voices(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
	""" Ends the threads of each voice a test starts, which would wait for its lines for ever. """
	made: list[Voice] = []
	init: Callable[..., None] = Voice.__init__

	def track(self: Voice, *arguments: object, **options: object) -> None:
		init(self, *arguments, **options)
		made.append(self)

	monkeypatch.setattr(Voice, "__init__", track)
	yield
	for voice in made:
		voice.end()


@pytest.fixture
def assistant(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> Assistant:
	""" Her reactions on a bubble and a pill, her chimes muted, with the default config. """
	def mute(_cue: str) -> None:
		""" Stands in for the chimes, which would ring on the speakers during the tests. """

	monkeypatch.setattr(avatar, "chime", mute)
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	return Assistant(avatar.Avatar(), pill.Pill(), Config.load())


@pytest.fixture(autouse=True)
def own_skins_and_chimes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
	""" The skin and the chimes read again from the test's data folders, and her tray icons drawn in the test's folder. """
	monkeypatch.setattr(skins, "ICONS", tmp_path / "icons")
	skins.CURRENT.clear()
	sounds.CURRENT.clear()
	yield
	skins.CURRENT.clear()
	sounds.CURRENT.clear()

