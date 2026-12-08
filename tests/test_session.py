""" Her sessions: the hook server that relays their events, and a `claude --print` played by `fake_claude.py`. """
# Imports
import json
import subprocess
import sys
import threading
import time
import urllib.request
from collections.abc import Callable, Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict

import clairechan.app as app_module
import clairechan.config
import clairechan.session as session_module
from clairechan import launcher
from clairechan.agents.accounts import Account
from clairechan.agents.conversations import Conversation
from clairechan.claude_code import hooks, stream, trust
from clairechan.config import DEFAULTS, Config
from clairechan.session import HookServer, Session, StreamSession

# Constants
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_claude.py")
WAIT_S: float = 20.0


# Functions
def wait_until(app: QApplication, done: Callable[[], bool]) -> None:
	deadline = time.monotonic() + WAIT_S
	while not done():
		assert time.monotonic() < deadline, "timed out"
		app.processEvents()
		time.sleep(0.01)


def ask_before_reading_windows(tool: str, _tool_input: JsonDict) -> str | None:
	return "It reads your mail." if tool == "mcp__clairechan__read_window" else None


def trust_nothing(_folder: Path) -> None:
	""" Stands in for trusting a folder, which would write in the user's Claude Code settings. """


@pytest.mark.parametrize("failure", [None, ConnectionError()])
def test_a_tool_asks_the_user_whenever_her_face_cannot_say_whether_it_must(
	failure: ConnectionError | None, monkeypatch: pytest.MonkeyPatch,
) -> None:
	answer: Future[JsonDict] = Future()
	if failure:
		answer.set_exception(failure)

	def ask(_kind: str, **_fields: object) -> Future[JsonDict]:
		return answer

	monkeypatch.setattr(app_module, "PEER", SimpleNamespace(ask=ask))
	monkeypatch.setattr(app_module, "ASK_FIRST_S", 0.05)
	assert app_module.ask_first("mcp__clairechan__press", {"element": "1"})
	assert app_module.ask_first("Bash", {"command": "ls"}) is None


def test_hooks_are_relayed_with_their_conversation_and_a_tool_call_may_have_to_ask_first(app: QApplication) -> None:
	server = HookServer(ask_before_reading_windows, StreamSession)
	posted: list[tuple[str, str]] = []

	def relay(conversation: str, event: JsonDict) -> None:
		posted.append((conversation, event["hook_event_name"]))

	server.posted.connect(relay)

	def post(tool: str) -> bytes:
		body = json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {}}).encode()
		with urllib.request.urlopen(urllib.request.Request(f"{server.url}/c1", body)) as response:
			return response.read()

	with ThreadPoolExecutor() as pool:
		asked, other = pool.submit(post, "mcp__clairechan__read_window"), pool.submit(post, "Read")
		while not (asked.done() and other.done() and len(posted) == 2):
			app.processEvents()

	assert json.loads(asked.result())["hookSpecificOutput"]["permissionDecision"] == "ask"
	assert other.result() == b""
	assert posted == [("c1", "PreToolUse"), ("c1", "PreToolUse")]


@pytest.fixture
def session(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[StreamSession]:
	""" A session on a fake Claude Code that writes every line it reads to `seen.jsonl`. """
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	monkeypatch.setattr(session_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	for name in ("APP_DATA", "HOME", "CAPTURES", "SCREENSHOTS"):
		monkeypatch.setattr(session_module, name, tmp_path / name.lower())
	(tmp_path / "app_data").mkdir()
	monkeypatch.setattr(trust, "trust", trust_nothing)
	monkeypatch.setattr(stream, "SEEN", tmp_path / "stream_lines.json")
	monkeypatch.setattr(hooks, "SEEN", tmp_path / "hook_payloads.json")
	account = Account("test", tmp_path / "config")
	session = StreamSession(Conversation("c1"), account, "http://127.0.0.1:1", "http://127.0.0.1:2", Config.load())
	yield session
	session.close()


def test_a_permission_request_is_relayed_and_the_answer_reaches_claude_code(
	app: QApplication, session: StreamSession, tmp_path: Path,
) -> None:
	asked: list[tuple[str, str, JsonDict]] = []
	limits: list[dict[str, float]] = []

	def on_asked(_session: StreamSession, request: str, tool: str, tool_input: JsonDict) -> None:
		asked.append((request, tool, tool_input))

	def on_limited(_session: StreamSession, used: dict[str, float], _allowed: bool) -> None:
		limits.append(used)

	session.asked.connect(on_asked)
	session.limited.connect(on_limited)
	session.send("hello")
	wait_until(app, lambda: bool(limits))
	assert limits == [{"five_hour": 0.25}]

	session.send("write notes.txt")
	wait_until(app, lambda: bool(asked))
	assert asked == [("r1", "Write", {"file_path": "notes.txt"})]

	session.answer("r1", {"file_path": "notes.txt"}, allowed=False)
	seen = tmp_path / "seen.jsonl"
	wait_until(app, lambda: "control_response" in seen.read_text(encoding="utf-8"))
	sent = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
	assert sent[0]["message"]["content"] == "hello"
	assert sent[-1]["response"]["response"] == {"behavior": "deny", "message": session_module.REFUSED}


def test_a_session_whose_claude_code_stops_by_itself_says_so_unlike_one_the_app_closes(
	app: QApplication, session: StreamSession,
) -> None:
	died: list[Session] = []
	session.died.connect(died.append)
	session.process.kill()
	wait_until(app, lambda: bool(died))
	assert died == [session]

	session.start(Config.load())
	session.close()
	session.process.wait(WAIT_S)
	for _ in range(50):
		app.processEvents()
	assert died == [session]


def test_a_restart_whose_old_process_is_heard_late_keeps_the_session_and_leaves_one_claude_code(
	app: QApplication, session: StreamSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
	config = Config.load()
	died: list[Session] = []
	session.died.connect(died.append)
	reads: list[subprocess.Popen[str]] = []
	spawns: list[int] = []
	late, heard = threading.Event(), threading.Event()
	read_output, popen = StreamSession.read_output, subprocess.Popen[str]

	def read_late(self: StreamSession, process: subprocess.Popen[str]) -> None:
		""" The reader of the first process this test restarts hears its end only once the next one is about to start. """
		reads.append(process)
		first = len(reads) == 1
		if first:
			late.wait(WAIT_S)
		read_output(self, process)
		if first:
			heard.set()

	def spawn(command: list[str], **options: Any) -> subprocess.Popen[str]:
		if command[1] == str(FAKE_CLAUDE):
			spawns.append(1)
			if len(spawns) == 2:
				late.set()
				heard.wait(WAIT_S)
		return popen(command, **options)

	monkeypatch.setattr(StreamSession, "read_output", read_late)
	monkeypatch.setattr(subprocess, "Popen", spawn)
	session.restart(config)
	old = session.process
	session.restart(config)
	assert heard.wait(WAIT_S)
	app.processEvents()
	assert died == []
	assert old.wait(WAIT_S) is not None
	assert session.process.poll() is None


def test_lines_that_are_not_events_are_skipped_and_the_session_goes_on(app: QApplication, session: StreamSession) -> None:
	limits: list[dict[str, float]] = []

	def on_limited(_session: StreamSession, used: dict[str, float], _allowed: bool) -> None:
		limits.append(used)

	session.limited.connect(on_limited)
	session.send("junk")
	wait_until(app, lambda: bool(limits))
	assert limits == [{"five_hour": 0.25}]


@pytest.mark.filterwarnings("ignore::pytest.PytestUnhandledThreadExceptionWarning")
def test_a_session_whose_reading_fails_says_it_died(
	app: QApplication, session: StreamSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
	def fail(_line: str) -> None:
		raise RuntimeError("unexpected")

	died: list[Session] = []
	session.died.connect(died.append)
	monkeypatch.setattr(session, "relay", fail)
	session.send("hello")
	wait_until(app, lambda: bool(died))
	assert died == [session]


def test_stopping_a_turn_interrupts_it_and_keeps_the_session(app: QApplication, session: StreamSession, tmp_path: Path) -> None:
	stopped: list[Session] = []
	session.stopped.connect(stopped.append)
	session.stop()
	session.on_hook({"hook_event_name": "UserPromptSubmit", "session_id": "s1", "transcript_path": "", "prompt": "work"})
	session.send("work")
	session.stop()
	wait_until(app, lambda: bool(stopped))
	assert stopped == [session]
	assert not session.busy
	sent = [json.loads(line) for line in (tmp_path / "seen.jsonl").read_text(encoding="utf-8").splitlines()]
	assert [row["type"] for row in sent] == ["user", "control_request"]
	assert session.process.poll() is None


def test_a_turn_marks_the_session_active(session: StreamSession) -> None:
	session.active_at = 0.0
	session.on_hook({"hook_event_name": "Stop", "session_id": "s1", "transcript_path": "", "last_assistant_message": "Ok"})
	assert session.active_at > 0.0


def test_her_sessions_go_through_rtk_when_it_is_installed_and_on(session: StreamSession) -> None:
	def rtk_hooks() -> list[JsonDict]:
		settings = json.loads(session.settings.read_text(encoding="utf-8"))
		return [hook for hook in settings["hooks"]["PreToolUse"] if hook.get("matcher") == "Bash"]

	assert rtk_hooks() == ([session_module.RTK_HOOK] if session_module.shutil.which("rtk") else [])
	session.write_settings(replace(Config.load(), rtk=False))
	assert rtk_hooks() == []


def test_each_session_has_its_own_prompt_and_settings_removed_once_it_closes(session: StreamSession) -> None:
	assert session.prompt.name == "c1.md"
	assert session.prompt.read_text(encoding="utf-8").startswith(session_module.SYSTEM_PROMPT)
	session.close()
	assert not session.prompt.exists()
	assert not session.settings.exists()


def test_a_conversation_is_resumed_once_claude_code_wrote_it(session: StreamSession, tmp_path: Path) -> None:
	assert session.resume() == ["--session-id", "c1"]
	(tmp_path / "config" / "projects" / "D--home").mkdir(parents=True)
	(tmp_path / "config" / "projects" / "D--home" / "c1.jsonl").write_text("{}", encoding="utf-8")
	assert session.resume() == ["--resume", "c1"]
	session.conversation.session = "c2"
	assert session.resume() == ["--resume", "c2"]



def test_a_role_runs_in_its_named_python_when_the_venv_has_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr("sys.executable", str(tmp_path / "python.exe"))
	assert launcher.role_python("Face") == str(tmp_path / "python.exe")
	(tmp_path / "Claire Face.exe").touch()
	assert launcher.role_python("Face") == str(tmp_path / "Claire Face.exe")

