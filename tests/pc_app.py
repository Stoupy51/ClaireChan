""" The fixtures of the PC app, which `conftest.py` loads on Windows only: its windows, her place on screen and her chimes.

The helpers that drive her assistant are here too: its permission requests, the commands it sends and her voice. """
# Imports
import itertools
import subprocess
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import WAIT_S

import clairechan.config
from clairechan.claude_code import panels
from clairechan.config import DEFAULTS, Config
from clairechan.face import avatar, sounds, turn
from clairechan.face.assistant import Assistant
from clairechan.face.avatar import pill
from clairechan.face.permission import asker as asker_module
from clairechan.link import to_core, to_face
from clairechan.modules import skins
from clairechan.voice.speech import Voice

# Constants
NUMBERS = itertools.count(1)
""" The numbers the core gives the requests: never twice. """


# Functions
@pytest.fixture(autouse=True)
def overlay_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" Her place on screen kept in a file of the test: in the user's registry, a test resizing her would move her real place. """
	def settings(_organization: str, application: str) -> QSettings:
		return QSettings(str(tmp_path / f"{application}.ini"), QSettings.Format.IniFormat)

	monkeypatch.setattr(avatar, "QSettings", settings)
	monkeypatch.setattr(pill, "QSettings", settings)


@pytest.fixture(autouse=True)
def no_plan_panels(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
	""" No test has a real `claude` tell the plan's limits or print `/context`, which would read the user's accounts.
	A reading `HubLink.refresh_limits` started ends with its test, before the real `claude` is back. """
	def nothing(*arguments: str, **_: object) -> subprocess.CompletedProcess[str]:
		return subprocess.CompletedProcess(arguments, 0, "")

	monkeypatch.setattr(panels, "run", nothing)
	yield
	for thread in threading.enumerate():
		if thread.name == "limits":
			thread.join(WAIT_S)


@pytest.fixture(autouse=True)
def own_sister_notes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" What her next turn learns of the sister sessions, in a file of the test: the user's would reach a test's commands. """
	monkeypatch.setattr(turn, "NOTES", tmp_path / "sister_notes.json")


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


@pytest.fixture
def core(monkeypatch: pytest.MonkeyPatch) -> list[to_core.ToCore]:
	""" What her face tells the core while she asks permission requests. """
	told: list[to_core.ToCore] = []
	monkeypatch.setattr(asker_module, "PEER", SimpleNamespace(send=told.append))
	return told


def ask(assistant: Assistant, tool: str, tool_input: JsonDict, title: str = "", *, open_: bool = False) -> int:
	""" The core gives her a permission request, which she asks, or shows as open when `open_`: its number. """
	number = next(NUMBERS)
	assistant.permissions.on_request(to_face.Permission(request=number, tool=tool, input=tool_input, title=title, open=open_))
	return number


def verdicts(core: list[to_core.ToCore]) -> list[tuple[int, bool | None]]:
	""" The verdicts her face told the core, as their request and answer. """
	return [(message.request, message.allowed) for message in core if isinstance(message, to_core.Verdict)]


def sent_by(assistant: Assistant) -> list[str]:
	""" The commands the assistant sends from now on. """
	sent: list[str] = []

	def keep(text: str, _origin: str) -> None:
		sent.append(text)

	assistant.turn.send.connect(keep)
	return sent


def say_it(assistant: Assistant, seconds: float = 0.0) -> None:
	""" Her voice starts saying a line that lasts `seconds`, as it tells her face. """
	assistant.on_speaking(((0.0, "e"), (seconds, "")))


@pytest.fixture(autouse=True)
def own_skins_and_chimes(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
	""" The skin and the chimes read again from the test's data folders, and her tray icons drawn in the test's folder. """
	monkeypatch.setattr(skins, "ICONS", tmp_path / "icons")
	skins.CURRENT.clear()
	sounds.CURRENT.clear()
	yield
	skins.CURRENT.clear()
	sounds.CURRENT.clear()

