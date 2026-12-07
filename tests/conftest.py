# Imports
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

import clairechan.config
from clairechan import i18n, matrix, modules, session
from clairechan.agents import conversations
from clairechan.claude_code import mcp_servers, trust
from clairechan.overlay import avatar, skin, sounds


# Functions
@pytest.fixture(scope="session")
def app() -> Iterator[QApplication]:
	os.environ["QT_QPA_PLATFORM"] = "offscreen"
	yield QApplication([])


@pytest.fixture(autouse=True)
def english(monkeypatch: pytest.MonkeyPatch) -> None:
	""" Her lines in English, the language of a fresh app, whatever language an earlier test heard. """
	monkeypatch.setattr(i18n, "heard", "en")


@pytest.fixture(autouse=True)
def overlay_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" Her place on screen kept in a file of the test: in the user's registry, a test resizing her would move her real place. """
	def settings(_organization: str, application: str) -> QSettings:
		return QSettings(str(tmp_path / f"{application}.ini"), QSettings.Format.IniFormat)

	monkeypatch.setattr(avatar, "QSettings", settings)


@pytest.fixture(autouse=True)
def own_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" Her own folder, where a conversation started nowhere works, in the test's `home`, the one the tests' sessions create:
	the user's `%APPDATA%\\ClaireChan\\home` does not exist on a fresh machine, and a test's agents have no business there.
	"""
	monkeypatch.setattr(conversations, "HOME", tmp_path / "home")



@pytest.fixture(autouse=True)
def own_tool_matrix(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The tool matrix, the MCP servers known and those of the user's Claude Code in files of the test, and no rule denying any. """
	monkeypatch.setattr(matrix, "FILE", tmp_path / "tools.toml")
	monkeypatch.setattr(mcp_servers, "KNOWN", tmp_path / "mcp_servers.json")
	monkeypatch.setattr(trust, "FILE", tmp_path / ".claude.json")
	session.DENIED.clear()


@pytest.fixture(autouse=True)
def own_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The user's config in a file of the test, so that no test reads or migrates the real one. """
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", tmp_path / "user" / "config.toml")
	monkeypatch.setattr(clairechan.config, "APP_DATA", tmp_path / "user")


@pytest.fixture(autouse=True)
def own_modules(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
	""" The user's data folders in the test's, empty, so that no skin or chime of the user's reaches a test. """
	monkeypatch.setattr(modules, "USER_MODULES", tmp_path / "modules")
	monkeypatch.setattr(skin, "ICONS", tmp_path / "icons")
	skin.CURRENT.clear()
	sounds.CURRENT.clear()
	yield
	skin.CURRENT.clear()
	sounds.CURRENT.clear()

