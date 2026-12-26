# Imports
import gc
import json
import os
import sqlite3
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from types import SimpleNamespace

import msgspec
import pytest
import recording
from fastapi.testclient import TestClient
from hub_clients import Connections, ears
from pwa_pages import Devtools, launched
from PySide6.QtWidgets import QApplication
from starlette.testclient import WebSocketTestSession
from starlette.types import Message
from waiting import WAIT_S

import clairechan.config
from clairechan import i18n, loopback, matrix, modules
from clairechan.app.sessions import session
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import catalog, hooks, mcp_servers, stream, trust, updates
from clairechan.config import DEFAULTS, Config
from clairechan.conversations import accounts, registry, usage_log
from clairechan.conversations.accounts import Account
from clairechan.conversations.registry import Conversation
from clairechan.engines import engine
from clairechan.hub.server import create_app
from clairechan.hub.store import Store, database
from clairechan.hub_protocol import events, sister_asks, sisters
from clairechan.link import Link

# Constants
pytest_plugins: list[str] = ["pc_app"] if sys.platform == "win32" else []
""" The fixtures of the PC app, which runs on Windows only: the server runs the other tests with this file. """
collect_ignore_glob: list[str] = ["fake_*.py"]
""" The fakes of the tests, which hold no doctest: those started as programs read their arguments as they load. """


# Functions
@pytest.fixture(scope="session")
def app() -> Iterator[QApplication]:
	os.environ["QT_QPA_PLATFORM"] = "offscreen"
	yield QApplication([])


@pytest.fixture(scope="session")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Iterator[Devtools]:
	""" One headless Chrome for the process, each test opening a page of its own in it. """
	yield from launched(tmp_path_factory)


@pytest.fixture(autouse=True)
def english(monkeypatch: pytest.MonkeyPatch) -> None:
	""" Her lines in English, the language of a fresh app, whatever language an earlier test heard. """
	monkeypatch.setattr(i18n, "heard", "en")


def pytest_runtest_setup(item: pytest.Item) -> None:
	""" Tells the recording which test runs, as a fixture's request does not type its test. """
	recording.RECORDER.module, recording.RECORDER.test = item.path.stem, item.name


def pytest_collection_finish() -> None:
	""" Keeps the imports out of the collection after each test, which would spend 120 ms walking them. """
	gc.collect()
	gc.freeze()


@pytest.fixture(autouse=True)
def cycles_freed_on_the_main_thread() -> Iterator[None]:
	""" The cyclic GC runs after each test, on the main thread, as in her processes.
	A cycle holding a Qt object, which Python otherwise frees on whichever thread allocates, crashes or hangs Qt in the next test. """
	gc.disable()
	yield
	gc.collect()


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

	def sent_link(link: Link, message: msgspec.Struct) -> None:
		recorder.note("link", json.loads(msgspec.json.encode(message)))
		send_link(link, message)

	monkeypatch.setattr(WebSocketTestSession, "send", sent)
	monkeypatch.setattr(WebSocketTestSession, "receive", received)
	monkeypatch.setattr(Link, "send", sent_link)
	yield
	recorder.files(tmp_path)
	recording.check(recorder.module, recorder.test, recorder.lines())


@pytest.fixture(autouse=True)
def unsynced_database(monkeypatch: pytest.MonkeyPatch) -> None:
	""" A hub database commits without waiting for the disk: a test's file is thrown away, and the commits of a new one took 1 s.
	The test reads and writes it beside its hub, each on a connection of its own. """
	monkeypatch.setattr(database, "SYNCHRONOUS", "OFF")
	monkeypatch.setattr(database, "sqlite3", SimpleNamespace(connect=Connections, Row=sqlite3.Row))


@pytest.fixture
def store(tmp_path: Path) -> Iterator[Store]:
	store = Store(tmp_path / "hub.db")
	yield store
	store.db.close()


@pytest.fixture
def client(store: Store, tmp_path: Path) -> Iterator[TestClient]:
	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as test_client:
		yield test_client


@pytest.fixture(autouse=True)
def own_folder(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" Her own folder, where a conversation started nowhere works, in the test's `home`, the one the tests' sessions create:
	the user's `%APPDATA%\\ClaireChan\\home` does not exist on a fresh machine, and a test's agents have no business there.
	"""
	monkeypatch.setattr(registry, "HOME", tmp_path / "home")



@pytest.fixture(autouse=True)
def own_accounts(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The accounts in a file of the test, so that no test reads or writes the folder of one of the user's logins. """
	monkeypatch.setattr(accounts, "FILE", tmp_path / "accounts.toml")


@pytest.fixture(autouse=True)
def own_tool_matrix(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The tool matrix, the MCP servers known and those of the user's Claude Code in files of the test, and no rule denying any. """
	monkeypatch.setattr(matrix, "FILE", tmp_path / "tools.toml")
	monkeypatch.setattr(mcp_servers, "KNOWN", tmp_path / "mcp_servers.json")
	monkeypatch.setattr(trust, "FILE", tmp_path / ".claude.json")
	session.DENIED.clear()


@pytest.fixture(autouse=True)
def own_model_catalog(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The versions of Claude's models in a file of the test, told by a stand-in for `claude` initializing,
	and an update of Claude Code that changes nothing. """
	offered = [
		{"value": model, "resolvedModel": f"claude-{model}-{version}"}
		for model, version in (("opus", "5-5"), ("sonnet", "5-5"), ("fable", "5-2"), ("haiku", "5-5"))
	]
	answer = json.dumps({"type": "control_response", "response": {"response": {"models": offered}}})
	monkeypatch.setattr(catalog, "FILE", tmp_path / "claude_models.json")
	monkeypatch.setattr(catalog, "HOME", tmp_path)
	monkeypatch.setattr(catalog, "COMMAND", (sys.executable, "-c", f"print({answer!r})"))
	monkeypatch.setattr(updates, "COMMAND", (sys.executable, "-c", ""))


@pytest.fixture(autouse=True)
def own_payloads(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The formats last seen of Claude Code in files of the test, so that its payloads never tell the running app that one broke. """
	monkeypatch.setattr(hooks, "SEEN", tmp_path / "user" / "payloads_seen.json")
	monkeypatch.setattr(stream, "SEEN", tmp_path / "user" / "lines_seen.json")


@pytest.fixture
def session_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	""" What a session writes, in the test's folder, with the default config and no folder trusted in the user's Claude Code. """
	def trust_nothing(*_: object) -> None:
		""" Stands in for trusting a folder, which would write in the user's Claude Code settings. """

	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	for name in ("APP_DATA", "HOME", "CAPTURES", "SCREENSHOTS"):
		monkeypatch.setattr(session, name, tmp_path / name.lower())
	monkeypatch.setattr(engine, "HOME", tmp_path / "home")
	monkeypatch.setattr(events, "CAPTURES", tmp_path / "captures")
	(tmp_path / "app_data").mkdir()
	monkeypatch.setattr(trust, "trust", trust_nothing)
	monkeypatch.setattr(trust, "prepare", trust_nothing)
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
		opened.close().result(WAIT_S)


@pytest.fixture(autouse=True)
def own_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The user's config in a file of the test, so that no test reads or migrates the real one. """
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", tmp_path / "user" / "config.toml")
	monkeypatch.setattr(clairechan.config, "APP_DATA", tmp_path / "user")


@pytest.fixture(autouse=True)
def own_addresses(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The addresses the named servers keep in the test's folder, so that no test takes the port of the running app. """
	monkeypatch.setattr(loopback, "FOLDER", tmp_path / "user")


@pytest.fixture(autouse=True)
def own_sisters(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The conversations and the requests of the sister sessions in the test's folder, so that no test meets those of the user's. """
	monkeypatch.setattr(sisters, "MADE", tmp_path / "user" / "sisters_made.json")
	monkeypatch.setattr(sister_asks, "FOLDER", tmp_path / "user" / "sister_asks")


@pytest.fixture(autouse=True)
def own_usage_log(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The log of what background agents used in a file of the test, so that no test sends the hub the user's own agents. """
	monkeypatch.setattr(usage_log, "USAGE_LOG", tmp_path / "user" / "usage.jsonl")


@pytest.fixture(autouse=True)
def own_modules(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
	""" The user's data folders in the test's, empty, so that no skin, chime or character of the user's reaches a test. """
	monkeypatch.setattr(modules, "USER_MODULES", tmp_path / "modules")

