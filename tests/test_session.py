""" Her sessions: the hook server that relays their events, and a `claude --print` played by `fake_claude.py`. """
# Imports
import io
import json
import subprocess
import sys
import threading
import urllib.request
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from claude_hooks import body, event
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import WAIT_S, eventually

import clairechan.app.process as process_module
import clairechan.app.sessions.prompt as prompt_module
import clairechan.app.sessions.session as session_module
from clairechan.app.sessions.hook_server import HookServer
from clairechan.app.sessions.session import Session
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import hooks, stream
from clairechan.config import Config
from clairechan.conversations.accounts import Account
from clairechan.conversations.registry import Conversation
from clairechan.engines.engine import Told
from clairechan.hub_protocol import to_hub
from clairechan.link import Reply, to_face

# Constants
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_claude.py")
KEPT: list[HookServer] = []
""" The hook servers a fake Claude Code posts to, kept for the life of the worker as the app keeps its own for its life.
The fake may post a hook after its test ended, which a deleted server would relay from its own thread into freed memory. """


# Functions
def ask_before_reading_windows(tool: str, _tool_input: JsonDict) -> str | None:
	return "It reads your mail." if tool == "mcp__clairechan__read_window" else None


def kept_hook_server() -> HookServer:
	""" A hook server for the sessions of a test on the fake Claude Code, which outlives the test. """
	server = HookServer(ask_before_reading_windows, StreamSession)
	KEPT.append(server)
	return server


@pytest.mark.parametrize("failure", [None, ConnectionError()])
def test_a_tool_asks_the_user_whenever_her_face_cannot_say_whether_it_must(
	failure: ConnectionError | None, monkeypatch: pytest.MonkeyPatch,
) -> None:
	answer: Future[Reply] = Future()
	if failure:
		answer.set_exception(failure)

	def ask(_message: to_face.Reason) -> Future[Reply]:
		return answer

	monkeypatch.setattr(process_module, "PEER", SimpleNamespace(ask=ask))
	monkeypatch.setattr(process_module, "ASK_FIRST_S", 0.05)
	assert process_module.ask_first("mcp__clairechan__press", {"element": "1"})
	assert process_module.ask_first("Bash", {"command": "ls"}) is None


def test_hooks_are_relayed_with_their_conversation_and_a_tool_call_may_have_to_ask_first(app: QApplication) -> None:
	server = HookServer(ask_before_reading_windows, StreamSession)
	posted: list[tuple[str, str]] = []

	def relay(conversation: str, event: hooks.Event) -> None:
		posted.append((conversation, type(event).__name__))

	server.posted.connect(relay)

	def post(tool: str) -> bytes:
		payload = body("PreToolUse", tool_name=tool, tool_input={})
		with urllib.request.urlopen(urllib.request.Request(f"{server.url}/c1", payload)) as response:
			return response.read()

	with ThreadPoolExecutor() as pool:
		asked, other = pool.submit(post, "mcp__clairechan__read_window"), pool.submit(post, "Read")
		eventually(lambda: asked.done() and other.done() and len(posted) == 2, "both hooks to be answered")

	assert json.loads(asked.result())["hookSpecificOutput"]["permissionDecision"] == "ask"
	assert other.result() == b""
	assert posted == [("c1", "PreToolUse"), ("c1", "PreToolUse")]


def deaths(session: Session) -> list[Session]:
	""" The sessions whose Claude Code `session` tells died, in order. """
	died: list[Session] = []

	def on_happened(dying: Session, told: Told) -> None:
		if isinstance(told, to_hub.Died):
			died.append(dying)

	session.happened.connect(on_happened)
	return died


@pytest.fixture
def session(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_files: None) -> Iterator[StreamSession]:
	""" A session on a fake Claude Code that writes every line it reads to `seen.jsonl`. """
	monkeypatch.setattr(session_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(stream, "SEEN", tmp_path / "stream_lines.json")
	account = Account("test", tmp_path / "config")
	session = StreamSession(Conversation("c1"), account, kept_hook_server().url, "http://127.0.0.1:2", Config.load())
	yield session
	session.close()


def test_a_permission_request_is_relayed_and_the_answer_reaches_claude_code(
	app: QApplication, session: StreamSession, tmp_path: Path,
) -> None:
	asked: list[tuple[str, str, JsonDict]] = []
	limits: list[dict[str, float]] = []

	def on_happened(_session: Session, told: Told) -> None:
		if isinstance(told, stream.Asked):
			asked.append((told.request, told.tool, told.input))
		elif isinstance(told, to_hub.Limits):
			limits.append(told.used)

	session.happened.connect(on_happened)
	session.send("hello")
	eventually(lambda: limits, "the limits to be told")
	assert limits == [{"five_hour": 0.25}]

	session.send("write notes.txt")
	eventually(lambda: asked, "the permission request")
	assert asked == [("r1", "Write", {"file_path": "notes.txt"})]

	session.answer("r1", {"file_path": "notes.txt"}, allowed=False)
	seen = tmp_path / "seen.jsonl"
	eventually(lambda: "control_response" in seen.read_text(encoding="utf-8"), "the answer to reach the agent")
	sent = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
	assert sent[0]["message"]["content"] == "hello"
	assert sent[-1]["response"]["response"] == {"behavior": "deny", "message": session_module.REFUSED}


def test_a_session_whose_claude_code_stops_by_itself_says_so_unlike_one_the_app_closes(
	app: QApplication, session: StreamSession,
) -> None:
	died = deaths(session)
	session.process.kill()
	eventually(lambda: died, "the session to die")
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
	died = deaths(session)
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

	def on_happened(_session: Session, told: Told) -> None:
		if isinstance(told, to_hub.Limits):
			limits.append(told.used)

	session.happened.connect(on_happened)
	session.send("junk")
	eventually(lambda: limits, "the limits to be told")
	assert limits == [{"five_hour": 0.25}]


def test_stopping_a_turn_interrupts_it_and_keeps_the_session(app: QApplication, session: StreamSession, tmp_path: Path) -> None:
	stopped: list[Session] = []
	session.stopped.connect(stopped.append)
	session.stop()
	session.on_hook(event("UserPromptSubmit", prompt="work"))
	session.send("work")
	session.stop()
	eventually(lambda: stopped, "the session to stop")
	assert stopped == [session]
	assert not session.busy
	sent = [json.loads(line) for line in (tmp_path / "seen.jsonl").read_text(encoding="utf-8").splitlines()]
	assert [row["type"] for row in sent] == ["user", "control_request"]
	assert session.process.poll() is None


def test_a_turn_told_to_stop_ends_on_the_qt_thread_whichever_thread_reads_its_last_line(
	app: QApplication, session: StreamSession,
) -> None:
	stopped: list[Session] = []
	session.stopped.connect(stopped.append)
	session.on_hook(event("UserPromptSubmit", prompt="work"))
	session.stopping = True
	finished = '{"type": "result", "is_error": false, "result": "Ok"}\n'
	process = SimpleNamespace(stdout=io.StringIO(finished), wait=lambda: 0)
	reader = threading.Thread(target=session.read_output, args=(process,))
	reader.start()
	reader.join(WAIT_S)
	assert session.busy
	assert not stopped

	app.processEvents()
	assert not session.busy
	assert stopped == [session]


@pytest.mark.parametrize(("installed", "wanted", "hooked"), [
	(True, True, True), (False, True, False), (True, False, False),
], ids=["installed-and-on", "not-installed", "switched-off"])
def test_her_sessions_go_through_rtk_only_when_it_is_installed_and_on(
	session: StreamSession, monkeypatch: pytest.MonkeyPatch, installed: bool, wanted: bool, hooked: bool,
) -> None:
	def which(_program: str) -> str | None:
		return "rtk.exe" if installed else None

	monkeypatch.setattr(session_module.shutil, "which", which)
	session.write_settings(replace(Config.load(), rtk=wanted))
	settings = json.loads(session.settings.read_text(encoding="utf-8"))
	bash_hooks = [hook for hook in settings["hooks"]["PreToolUse"] if hook.get("matcher") == "Bash"]
	assert bash_hooks == ([session_module.RTK_HOOK] if hooked else [])


def test_each_session_has_its_own_prompt_and_settings_removed_once_it_closes(session: StreamSession) -> None:
	assert session.prompt.read_text(encoding="utf-8").startswith(prompt_module.SYSTEM_PROMPT)
	session.close()
	assert not session.prompt.exists()
	assert not session.settings.exists()


def test_a_closed_session_leaves_its_claude_code_waited_for_and_its_pipes_closed(session: StreamSession) -> None:
	process = session.process
	pipes = [process.stdin, process.stdout, process.stderr]
	session.close()
	eventually(
		lambda: process.returncode is not None and all(pipe and pipe.closed for pipe in pipes),
		"Claude Code to be waited for and its pipes closed",
	)


def test_a_conversation_is_resumed_once_claude_code_wrote_it(session: StreamSession, tmp_path: Path) -> None:
	assert session.resume() == ["--session-id", "c1"]
	(tmp_path / "config" / "projects" / "D--home").mkdir(parents=True)
	(tmp_path / "config" / "projects" / "D--home" / "c1.jsonl").write_text("{}", encoding="utf-8")
	assert session.resume() == ["--resume", "c1"]
	session.conversation.session = "c2"
	(tmp_path / "config" / "projects" / "D--home" / "c2.jsonl").write_text("{}", encoding="utf-8")
	assert session.resume() == ["--resume", "c2"]

