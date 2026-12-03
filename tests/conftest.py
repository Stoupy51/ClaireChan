# Imports
import os
from collections.abc import Iterator
from pathlib import Path

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication

from clairechan import i18n
from clairechan.overlay import avatar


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

