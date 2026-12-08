""" The remote control mode's session: `claude --remote-control` in a pseudo-terminal, played by `FakePty`, typed into,
its permission dialogs answered through the hook server. """
# Imports
import base64
import json
import queue
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, ClassVar, Self

import pytest
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict

import clairechan.config
import clairechan.remote_control as remote_module
import clairechan.session as session_module
from clairechan.agents.accounts import Account
from clairechan.agents.conversations import Conversation
from clairechan.claude_code import hooks, trust
from clairechan.config import DEFAULTS, Config
from clairechan.remote_control import RemoteSession
from clairechan.session import HookServer, Session

# Constants
FAKE_REMOTE_CLAUDE: Path = Path(__file__).with_name("fake_remote_claude.py")
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_claude.py")
RUN: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
""" Runs a process, which the `session` fixture replaces to kill none. """
WAIT_S: float = 20.0
READY: str = "Remote Control active https://claude.ai/code/session_01AbC\r\n"


# Classes
class FakePty:
	""" Stands in for the pseudo-terminal: draws what a test gives it, keeps what the session types, ends on None. """
	spawned: ClassVar[list[FakePty]] = []

	def __init__(self, argv: list[str]) -> None:
		self.argv = argv
		self.output: queue.Queue[str | None] = queue.Queue()
		self.typed: list[str] = []
		self.alive = True
		self.pid = 0

	@classmethod
	def spawn(cls, argv: list[str], **_options: Any) -> Self:
		pty = cls(argv)
		cls.spawned.append(pty)
		return pty

	def isalive(self) -> bool:
		return self.alive

	def read(self, _size: int) -> str:
		if (text := self.output.get()) is None:
			self.alive = False
			raise EOFError
		return text

	def write(self, text: str) -> None:
		self.typed.append(text)


# Functions
def wait_until(app: QApplication, done: Callable[[], bool]) -> None:
	deadline = time.monotonic() + WAIT_S
	while not done():
		assert time.monotonic() < deadline, "timed out"
		app.processEvents()
		time.sleep(0.01)


def never_ask(_tool: str, _tool_input: JsonDict) -> str | None:
	return None


def trust_nothing(_folder: Path) -> None:
	""" Stands in for trusting a folder, which would write in the user's Claude Code settings. """


def kill_nothing(*_arguments: Any, **_options: Any) -> subprocess.CompletedProcess[str]:
	""" Stands in for `taskkill`, the fake terminal having no process. """
	return subprocess.CompletedProcess([], 0)


def hook(name: str, **fields: object) -> JsonDict:
	return {"hook_event_name": name, "session_id": "s1", "transcript_path": "", **fields}


@pytest.fixture
def server(app: QApplication) -> HookServer:
	return HookServer(never_ask, RemoteSession)


@pytest.fixture
def session(server: HookServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[RemoteSession]:
	""" The session on a `FakePty` that already shows Remote Control's address, its hooks followed as the core does. """
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	monkeypatch.setattr(remote_module, "PtyProcess", FakePty)
	monkeypatch.setattr(session_module.subprocess, "run", kill_nothing)
	for name in ("APP_DATA", "HOME", "CAPTURES", "SCREENSHOTS"):
		monkeypatch.setattr(session_module, name, tmp_path / name.lower())
	(tmp_path / "app_data").mkdir()
	monkeypatch.setattr(trust, "trust", trust_nothing)
	monkeypatch.setattr(hooks, "SEEN", tmp_path / "hook_payloads.json")
	FakePty.spawned.clear()
	session = RemoteSession(Conversation("c1"), Account("test", tmp_path / "config"), server.url, "http://127.0.0.1:2", Config.load())

	def follow(_conversation: str, event: JsonDict) -> None:
		session.on_hook(event)

	server.posted.connect(follow)
	FakePty.spawned[-1].output.put(READY)
	yield session
	session.close()
	FakePty.spawned[-1].output.put(None)


def test_the_session_runs_remote_control_and_is_ready_once_it_shows_its_address(app: QApplication, session: RemoteSession) -> None:
	wait_until(app, session.started.is_set)
	assert session.link == "https://claude.ai/code/session_01AbC"
	argv = FakePty.spawned[-1].argv
	assert "--effort" not in argv
	session.conversation.model, session.conversation.effort = "haiku", "high"
	session.restart(Config.load())
	picked = FakePty.spawned[-1].argv
	assert (picked[picked.index("--model") + 1], picked[picked.index("--effort") + 1]) == ("haiku", "high")
	assert argv[argv.index("--remote-control") + 1] == "ClaireChan"
	assert argv[argv.index("--session-id") + 1] == "c1"
	settings = json.loads(session.settings.read_text(encoding="utf-8"))
	assert settings["hooks"][hooks.PERMISSION_REQUEST][0]["hooks"][0]["timeout"] > remote_module.ANSWER_WAIT_S
	assert settings["inputNeededNotifEnabled"]


def test_a_prompt_is_typed_then_entered_and_one_that_starts_no_turn_shows_the_screen(
	app: QApplication, session: RemoteSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(remote_module, "SUBMIT_WAIT_MS", 600)
	wait_until(app, session.started.is_set)
	stuck: list[str] = []

	def on_stuck(_session: Session, screen: str) -> None:
		stuck.append(screen)

	session.stuck.connect(on_stuck)
	session.send("hello")
	wait_until(app, lambda: bool(stuck))
	assert FakePty.spawned[-1].typed == ["hello", "\r"]
	assert "Remote Control active" in stuck[0]


def test_a_permission_request_waits_for_the_spoken_answer(app: QApplication, server: HookServer, session: RemoteSession) -> None:
	asked: list[str] = []

	def on_asked(asking: Session, request: str, tool: str, tool_input: JsonDict) -> None:
		asked.append(tool)
		asking.answer(request, tool_input, allowed=False)

	session.asked.connect(on_asked)

	def post() -> JsonDict:
		body = json.dumps(hook(hooks.PERMISSION_REQUEST, tool_name="Write", tool_input={"file_path": "a.txt"})).encode()
		with urllib.request.urlopen(urllib.request.Request(f"{server.url}/c1", body)) as response:
			return json.loads(response.read())

	with ThreadPoolExecutor() as pool:
		reply = pool.submit(post)
		wait_until(app, reply.done)
	assert asked == ["Write"]
	assert reply.result()["hookSpecificOutput"]["decision"] == {"behavior": "deny", "message": session_module.REFUSED}


def test_what_fills_the_context_is_asked_of_a_copy_of_the_conversation_that_is_kept_nowhere(
	app: QApplication, session: RemoteSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	seen = tmp_path / "seen.jsonl"
	monkeypatch.setattr(session_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(seen)))
	ran: list[list[str]] = []

	def run(argv: list[str], **options: Any) -> subprocess.CompletedProcess[str]:
		ran.append(argv)
		return RUN(argv, **options) if argv[0] == sys.executable else kill_nothing()

	monkeypatch.setattr(subprocess, "run", run)
	measured: list[JsonDict] = []

	def on_measured(_session: Session, breakdown: JsonDict) -> None:
		measured.append(breakdown)

	session.measured.connect(on_measured)
	session.measure()
	assert not ran
	session.transcript = str(tmp_path / "s1.jsonl")
	session.measure()
	wait_until(app, lambda: bool(measured))
	assert (measured[0]["used"], measured[0]["window"], measured[0]["mcp_deferred"]) == (1200, 200_000, ["mcp__a__b"])
	argv = ran[0]
	assert argv[argv.index("--resume"):][:4] == ["--resume", "s1", "--fork-session", "--no-session-persistence"]
	assert "--settings" in argv and "--remote-control" not in argv
	assert json.loads(seen.read_text(encoding="utf-8"))["request"]["subtype"] == "get_context_usage"


def test_a_terminal_that_ends_by_itself_is_told(app: QApplication, session: RemoteSession) -> None:
	died: list[Session] = []
	session.died.connect(died.append)
	FakePty.spawned[-1].output.put(None)
	wait_until(app, lambda: bool(died))
	assert died == [session]


def test_a_real_pseudo_terminal_runs_the_session_through_cmd_and_takes_what_is_typed(
	app: QApplication, server: HookServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	""" Through pywinpty and cmd.exe as the app runs them, with a script in place of `claude`. """
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	monkeypatch.setattr(session_module, "COMMAND", (sys.executable, str(FAKE_REMOTE_CLAUDE)))
	for name in ("APP_DATA", "HOME", "CAPTURES", "SCREENSHOTS"):
		monkeypatch.setattr(session_module, name, tmp_path / name.lower())
	(tmp_path / "app_data").mkdir()
	monkeypatch.setattr(trust, "trust", trust_nothing)
	monkeypatch.setattr(hooks, "SEEN", tmp_path / "hook_payloads.json")
	session = RemoteSession(Conversation("c1"), Account("test", tmp_path / "config"), server.url, "http://127.0.0.1:2", Config.load())
	try:
		wait_until(app, session.started.is_set)
		assert session.link == "https://claude.ai/code/session_01Real"
		session.send("bonjour, ça va ?")
		wait_until(app, lambda: "Typed: bonjour, ça va ?" in session.text())
	finally:
		session.close()


def test_a_permission_request_nobody_answers_by_voice_is_left_to_the_dialog_of_claude_code(
	app: QApplication, server: HookServer, session: RemoteSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(remote_module, "ANSWER_WAIT_S", 0.2)
	expired: list[str] = []

	def on_expired(_session: Session, request: str) -> None:
		expired.append(request)

	session.expired.connect(on_expired)

	def post() -> JsonDict:
		body = json.dumps(hook(hooks.PERMISSION_REQUEST, tool_name="Write", tool_input={"file_path": "a.txt"})).encode()
		with urllib.request.urlopen(urllib.request.Request(f"{server.url}/c1", body)) as response:
			return json.loads(response.read())

	with ThreadPoolExecutor() as pool:
		reply = pool.submit(post)
		wait_until(app, lambda: reply.done() and bool(expired))
	assert reply.result() == {}
	assert not session.requests


def test_a_turn_stops_on_escape_and_a_picture_reaches_the_terminal_as_a_file(
	app: QApplication, session: RemoteSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(session_module, "CAPTURES", tmp_path)
	wait_until(app, session.started.is_set)
	stopped: list[Session] = []
	session.stopped.connect(stopped.append)
	session.stop()
	session.on_hook(hook("UserPromptSubmit", prompt="compte jusqu'à 100"))
	session.stop()
	assert stopped == [session]
	assert not session.busy

	session.send("Et ça ?", [("image/png", base64.b64encode(b"png").decode())])
	picture = next(tmp_path.glob("pasted-*.png"))
	assert picture.read_bytes() == b"png"
	assert FakePty.spawned[-1].typed == [remote_module.ESCAPE, f"Et ça ? (pictures: {picture})"]


def test_a_prompt_sent_while_the_session_starts_is_typed_once_it_is_ready(
	app: QApplication, server: HookServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	""" As a phone's prompt to a conversation whose Claude Code the hub just had start. """
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	monkeypatch.setattr(remote_module, "PtyProcess", FakePty)
	monkeypatch.setattr(remote_module, "READY_POLL_MS", 10)
	monkeypatch.setattr(session_module.subprocess, "run", kill_nothing)
	for name in ("APP_DATA", "HOME", "CAPTURES", "SCREENSHOTS"):
		monkeypatch.setattr(session_module, name, tmp_path / name.lower())
	(tmp_path / "app_data").mkdir()
	monkeypatch.setattr(trust, "trust", trust_nothing)
	monkeypatch.setattr(hooks, "SEEN", tmp_path / "hook_payloads.json")
	session = RemoteSession(Conversation("c1"), Account("default"), server.url, "http://127.0.0.1:2", Config.load())
	try:
		session.send("Bonjour")
		assert session.occupied
		assert FakePty.spawned[-1].typed == []
		FakePty.spawned[-1].output.put(READY)
		wait_until(app, lambda: FakePty.spawned[-1].typed == ["Bonjour", "\r"])
	finally:
		session.close()
		FakePty.spawned[-1].output.put(None)

