# Imports
import json
import os
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
import recording
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import QApplication
from starlette.testclient import WebSocketTestSession
from starlette.types import Message

import clairechan.config
from clairechan import i18n, matrix, modules, session
from clairechan.agents import conversations, usage_log
from clairechan.agents.accounts import Account
from clairechan.agents.conversations import Conversation
from clairechan.assistant import Assistant
from clairechan.claude_code import hooks, mcp_servers, trust
from clairechan.config import DEFAULTS, Config
from clairechan.link import Link
from clairechan.overlay import avatar, skin, sounds
from clairechan.session import StreamSession

# Constants
collect_ignore_glob: list[str] = ["fake_*.py"]
""" The fakes of the tests, which hold no doctest: those started as programs read their arguments as they load. """


# Functions
@pytest.fixture(scope="session")
def app() -> Iterator[QApplication]:
	os.environ["QT_QPA_PLATFORM"] = "offscreen"
	yield QApplication([])


@pytest.fixture(autouse=True)
def english(monkeypatch: pytest.MonkeyPatch) -> None:
	""" Her lines in English, the language of a fresh app, whatever language an earlier test heard. """
	monkeypatch.setattr(i18n, "heard", "en")


def pytest_runtest_setup(item: pytest.Item) -> None:
	""" Tells the recording which test runs, as a fixture's request does not type its test. """
	recording.RECORDER.module, recording.RECORDER.test = item.path.stem, item.name


@pytest.fixture(autouse=True)
def recorded(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Iterator[None]:
	""" The shapes of what the test sends over the hub's WebSockets and the line between the core and the face, and of its files.
	They are compared at its end with `tests/recordings/`, and a change of format must be written there again on purpose. """
	recorder = recording.RECORDER
	recorder.seen.clear()
	send, receive, send_link = WebSocketTestSession.send, WebSocketTestSession.receive, Link.send

	def sent(socket: WebSocketTestSession, message: Message) -> None:
		recorder.wire(f"hub {socket.scope['path'].removeprefix('/ws/')}>hub", message.get("text", message.get("bytes")))
		send(socket, message)

	def received(socket: WebSocketTestSession) -> Message:
		message = receive(socket)
		recorder.wire(f"hub hub>{socket.scope['path'].removeprefix('/ws/')}", message.get("text", message.get("bytes")))
		return message

	def sent_link(link: Link, kind: str, **fields: object) -> None:
		recorder.note("link", json.loads(json.dumps({"kind": kind, **fields}, default=str)))
		send_link(link, kind, **fields)

	monkeypatch.setattr(WebSocketTestSession, "send", sent)
	monkeypatch.setattr(WebSocketTestSession, "receive", received)
	monkeypatch.setattr(Link, "send", sent_link)
	yield
	recorder.files(tmp_path)
	recording.check(recorder.module, recorder.test, recorder.lines())


@pytest.fixture(autouse=True)
def overlay_settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" Her place on screen kept in a file of the test: in the user's registry, a test resizing her would move her real place. """
	def settings(_organization: str, application: str) -> QSettings:
		return QSettings(str(tmp_path / f"{application}.ini"), QSettings.Format.IniFormat)

	monkeypatch.setattr(avatar, "QSettings", settings)


@pytest.fixture
def assistant(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> Assistant:
	""" Her reactions on a bubble and a pill, her chimes muted, with the default config. """
	def mute(_cue: str) -> None:
		""" Stands in for the chimes, which would ring on the speakers during the tests. """

	monkeypatch.setattr(avatar, "chime", mute)
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	return Assistant(avatar.Avatar(), avatar.Pill(), Config.load())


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


@pytest.fixture
def session_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	""" What a session writes, in the test's folder, with the default config and no folder trusted in the user's Claude Code. """
	def trust_nothing(_folder: Path) -> None:
		""" Stands in for trusting a folder, which would write in the user's Claude Code settings. """

	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	for name in ("APP_DATA", "HOME", "CAPTURES", "SCREENSHOTS"):
		monkeypatch.setattr(session, name, tmp_path / name.lower())
	(tmp_path / "app_data").mkdir()
	monkeypatch.setattr(trust, "trust", trust_nothing)
	monkeypatch.setattr(hooks, "SEEN", tmp_path / "hook_payloads.json")


@pytest.fixture
def started_session(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_files: None,
) -> Iterator[Callable[[Config], StreamSession]]:
	""" Starts a session on a Claude Code that reads and says nothing, in the test's folders, and closes the ones it started. """
	monkeypatch.setattr(session, "COMMAND", (sys.executable, "-c", "import sys; sys.stdin.read()"))
	started: list[StreamSession] = []

	def start(config: Config) -> StreamSession:
		account = Account("perso", tmp_path / "config")
		started.append(StreamSession(Conversation("c1"), account, "http://127.0.0.1:1", "http://127.0.0.1:2", config))
		return started[-1]

	yield start
	for opened in started:
		opened.close()


@pytest.fixture(autouse=True)
def own_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The user's config in a file of the test, so that no test reads or migrates the real one. """
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", tmp_path / "user" / "config.toml")
	monkeypatch.setattr(clairechan.config, "APP_DATA", tmp_path / "user")


@pytest.fixture(autouse=True)
def own_usage_log(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The log of what background agents used in a file of the test, so that no test sends the hub the user's own agents. """
	monkeypatch.setattr(usage_log, "USAGE_LOG", tmp_path / "user" / "usage.jsonl")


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

