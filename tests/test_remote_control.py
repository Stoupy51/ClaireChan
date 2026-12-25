""" The remote control mode's session: `claude --remote-control` in a pseudo-terminal, played by `FakePty`, typed into,
its permission dialogs answered through the hook server. """
# Imports
import base64
import json
import queue
import subprocess
import sys
import threading
import urllib.request
import weakref
from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import ClassVar, Self

import pytest
import stouputils as stp
from claude_hooks import body, event
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

import clairechan.app.sessions.remote.session as remote_module
import clairechan.app.sessions.session as session_module
from clairechan.app.sessions.hook_server import HookServer
from clairechan.app.sessions.remote import turns
from clairechan.app.sessions.remote.session import RemoteSession
from clairechan.app.sessions.remote.workers import HELD, work
from clairechan.app.sessions.session import Session
from clairechan.claude_code import COMPACTED, CONFIG_VAR, hooks, stream, terminal, transcripts
from clairechan.claude_code.panels import Limit, PlanUsage
from clairechan.config import Config
from clairechan.conversations.accounts import Account
from clairechan.conversations.registry import Conversation
from clairechan.engines.engine import Told
from clairechan.hub_protocol import events, to_hub, to_runner

# Constants
FAKE_REMOTE_CLAUDE: Path = Path(__file__).with_name("fake_remote_claude.py")
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_claude.py")
RUN: Callable[..., subprocess.CompletedProcess[str]] = subprocess.run
""" Runs a process, which a test replaces to record what it runs. """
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
	def spawn(cls, argv: list[str], **_options: object) -> Self:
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

	def close(self, **_options: object) -> None:
		self.alive = False


# Functions
def never_ask(_tool: str, _tool_input: JsonDict) -> str | None:
	return None


def kill_nothing(_pid: int) -> None:
	""" Stands in for `stp.kill_process_tree`, the fake terminal having no process. """


@pytest.fixture
def server(app: QApplication) -> HookServer:
	return HookServer(never_ask, RemoteSession)


def post_permission_request(server: HookServer) -> JsonDict:
	""" The hook of a permission dialog, which Claude Code posts and waits the reply of. """
	payload = body(hooks.PERMISSION_REQUEST, tool_name="Write", tool_input={"file_path": "a.txt"})
	with urllib.request.urlopen(urllib.request.Request(f"{server.url}/c1", payload)) as response:
		return json.loads(response.read())


@pytest.fixture
def wait_s() -> float:
	""" The `permission_wait_s` of the session's config: none, so that a request waits without end. """
	return 0.0


@pytest.fixture
def session(
	server: HookServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_files: None, wait_s: float,
) -> Iterator[RemoteSession]:
	""" The session on a `FakePty` that already shows Remote Control's address, its hooks followed as the core does. """
	monkeypatch.setattr(remote_module, "PtyProcess", FakePty)
	monkeypatch.setattr(stp, "kill_process_tree", kill_nothing)
	FakePty.spawned.clear()
	config = replace(Config.load(), permission_wait_s=wait_s)
	session = RemoteSession(Conversation("c1"), Account("test", tmp_path / "config"), server.url, "http://127.0.0.1:2", config)

	def follow(_conversation: str, event: hooks.Event) -> None:
		session.on_hook(event)

	server.posted.connect(follow)
	FakePty.spawned[-1].output.put(READY)
	yield session
	join_turns()
	session.close()
	FakePty.spawned[-1].output.put(None)


def join_turns() -> None:
	""" Waits for the threads that read what a turn left. """
	for thread in threading.enumerate():
		if thread.name == "turn":
			thread.join(timeout=10)


@pytest.fixture
def told(session: RemoteSession) -> list[Told]:
	""" What the session tells, as the core receives it. """
	items: list[Told] = []

	def keep(_session: Session, item: Told) -> None:
		items.append(item)

	session.happened.connect(keep)
	return items


@pytest.mark.parametrize(("wait_s", "timeout"), [
	(0.0, remote_module.ENDLESS_S + remote_module.MARGIN_S),
	(30.0, 30.0 + remote_module.MARGIN_S),
])
def test_the_session_is_ready_once_it_shows_its_address_and_its_dialog_hook_outlasts_the_wait_the_config_sets(
	app: QApplication, session: RemoteSession, timeout: float,
) -> None:
	eventually(session.started.is_set, "the session to start")
	assert session.link == "https://claude.ai/code/session_01AbC"
	argv = FakePty.spawned[-1].argv
	assert argv[argv.index("--session-id") + 1] == "c1"
	settings = json.loads(session.settings.read_text(encoding="utf-8"))
	assert settings["hooks"][hooks.PERMISSION_REQUEST][0]["hooks"][0]["timeout"] == timeout


def test_the_model_and_effort_of_the_conversation_reach_claude_code_once_it_starts_again(
	app: QApplication, session: RemoteSession,
) -> None:
	eventually(session.started.is_set, "the session to start")
	assert "--effort" not in FakePty.spawned[-1].argv
	session.conversation.model, session.conversation.effort = "haiku", "high"
	session.restart(Config.load())
	picked = FakePty.spawned[-1].argv
	assert (picked[picked.index("--model") + 1], picked[picked.index("--effort") + 1]) == ("haiku", "high")


def test_the_effort_of_the_config_applies_unless_the_conversation_picks_its_own(
	app: QApplication, session: RemoteSession,
) -> None:
	eventually(session.started.is_set, "the session to start")
	config = replace(Config.load(), effort="high")
	session.restart(config)
	argv = FakePty.spawned[-1].argv
	assert argv[argv.index("--effort") + 1] == "high"
	session.conversation.effort = "low"
	session.restart(config)
	argv = FakePty.spawned[-1].argv
	assert argv[argv.index("--effort") + 1] == "low"


def test_the_address_a_terminal_shows_after_a_restart_replaced_it_leaves_the_new_one_starting(
	app: QApplication, session: RemoteSession,
) -> None:
	""" As when the thread reading the old terminal posted it just before the restart: a prompt typed then would be lost. """
	eventually(session.started.is_set, "the session to start")
	replaced = FakePty.spawned[-1]
	session.restart(Config.load())
	session.linked.emit(replaced, "https://claude.ai/code/session_old")
	replaced.output.put(None)
	assert not session.started.is_set()
	assert session.link != "https://claude.ai/code/session_old"


@pytest.mark.parametrize("ending", ["stop_hook_summary", "turn_duration"])
def test_the_stop_hooks_of_a_turn_run_until_its_transcript_holds_their_end(
	app: QApplication, session: RemoteSession, tmp_path: Path, ending: str,
) -> None:
	transcript = tmp_path / "turn.jsonl"
	transcript.write_text('{"type": "assistant"}\n', encoding="utf-8")
	# A Codex turn ends with no transcript
	session.on_hook(hooks.Stop(session_id="c1", transcript_path="", last_assistant_message="Done."))
	assert not session.stop_hooks_running()

	session.on_hook(hooks.Stop(session_id="c1", transcript_path=str(transcript), last_assistant_message="Done."))
	assert session.stop_hooks_running()
	transcript.write_text(f'{{"type": "assistant"}}\n{{"type": "system", "subtype": "{ending}"}}\n', encoding="utf-8")
	assert not session.stop_hooks_running()


def test_a_prompt_is_typed_then_entered_and_one_that_starts_no_turn_shows_the_screen(
	app: QApplication, session: RemoteSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(remote_module, "SUBMIT_WAIT_MS", 600)
	eventually(session.started.is_set, "the session to start")
	stuck: list[str] = []

	def on_stuck(_session: Session, screen: str) -> None:
		stuck.append(screen)

	session.stuck.connect(on_stuck)
	session.send("hello")
	eventually(lambda: stuck, "the screen she is stuck on")
	assert FakePty.spawned[-1].typed == ["hello", "\r"]
	assert "Remote Control active" in stuck[0]

	# The conversation would wait for that turn forever: a stop ends it
	stopped: list[Session] = []
	session.stopped.connect(stopped.append)
	session.stop()
	assert stopped == [session]
	assert not session.occupied

	# One stopped before that wait ended is not stuck
	session.send("hello again")
	session.stop()
	session.check_submitted(session.submitted)
	assert len(stuck) == 1


def test_a_session_another_account_wrote_is_copied_to_this_one_then_takes_the_prompt_that_waited(
	app: QApplication, session: RemoteSession, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(remote_module, "READY_POLL_MS", 1)
	eventually(session.started.is_set, "the first session to start")
	session.restart(Config.load())
	session.send("hello")
	pty = FakePty.spawned[-1]
	asked = ("This session belongs to another account", ("Exit Claude Code", "Change login", "Copy to me@example.com and continue"))
	confirmed = ("Copy this session to me@example.com?", ("Continue", "Go Back"))
	for (title, options), chosen in [*((asked, option) for option in asked[1]), (confirmed, "Go Back"), (confirmed, "Continue")]:
		rows = "\r\n".join(f"  {terminal.PROMPT if option == chosen else ' '} {option}" for option in options)
		for _ in range(2):
			pty.output.put(f"\x1b[2J\x1b[H  {title}\r\n\r\n{rows}\r\n")
	eventually(lambda: len(pty.typed) >= 5, "the keys that answer the dialogs")
	assert pty.typed == [terminal.DOWN, terminal.DOWN, terminal.ENTER, terminal.UP, terminal.ENTER]
	# In the app's hidden terminal Claude Code draws its prompt with a plain ">"
	pty.output.put(f"\x1b[2J\x1b[H  Copied to me@example.com.\r\n{terminal.RULE * 9}\r\n> \r\n")
	eventually(lambda: pty.typed[5:] == ["hello", "\r"], "the prompt that waited")


def test_a_blocked_call_is_asked_and_allowing_it_types_its_keys(
	app: QApplication, session: RemoteSession, told: list[Told],
) -> None:
	session.hub_listens = True
	FakePty.spawned[-1].output.put(
		f"\r\n{terminal.BULLET} Blocked by auto mode: Destructive\r\n  bash probe.sh\r\n  ctrl+x o to allow once\r\n",
	)
	eventually(lambda: any(isinstance(item, stream.Asked) for item in told), "the question of the blocked call")
	asked = next(item for item in told if isinstance(item, stream.Asked))
	assert asked.input["command"] == "bash probe.sh"
	session.answer(asked.request, asked.input, allowed=True)
	assert FakePty.spawned[-1].typed == [terminal.ALLOW_ONCE]
	assert session.busy


def test_a_permission_request_waits_for_the_spoken_answer(app: QApplication, server: HookServer, session: RemoteSession) -> None:
	asked: list[str] = []

	def on_happened(asking: Session, told: Told) -> None:
		if isinstance(told, stream.Asked):
			asked.append(told.tool)
			asking.answer(told.request, told.input, allowed=False)

	session.happened.connect(on_happened)

	with ThreadPoolExecutor() as pool:
		reply = pool.submit(post_permission_request, server)
		eventually(reply.done, "the reply")
	assert asked == ["Write"]
	assert reply.result()["hookSpecificOutput"]["decision"] == {"behavior": "deny", "message": session_module.REFUSED}


def test_a_permission_request_waits_without_end_when_the_config_sets_no_limit(
	app: QApplication, server: HookServer, session: RemoteSession,
) -> None:
	asked: list[str] = []
	answered: list[str] = []

	def on_happened(_asking: Session, told: Told) -> None:
		if isinstance(told, stream.Asked):
			asked.append(told.request)
		elif isinstance(told, to_hub.Answered):
			answered.append(told.request)

	session.happened.connect(on_happened)
	with ThreadPoolExecutor() as pool:
		reply = pool.submit(post_permission_request, server)
		eventually(lambda: asked, "the request to be asked")
		assert session.waits[asked[0]].interval() == round(remote_module.ENDLESS_S * 1000)
		assert not reply.done()
		session.answer(asked[0], {"file_path": "a.txt"}, allowed=True)
		eventually(reply.done, "the reply")
	assert reply.result()["hookSpecificOutput"]["decision"]["behavior"] == "allow"
	assert answered == asked
	assert not session.waits


def test_what_fills_the_context_is_asked_of_a_copy_of_the_conversation_that_is_kept_nowhere(
	app: QApplication, session: RemoteSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	seen = tmp_path / "seen.jsonl"
	monkeypatch.setattr(session_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(seen)))
	ran: list[list[str]] = []

	def run(argv: list[str], **options: object) -> subprocess.CompletedProcess[str]:
		ran.append(argv)
		return RUN(argv, **options)

	monkeypatch.setattr(subprocess, "run", run)
	measured: list[to_hub.Context] = []

	def on_happened(_session: Session, told: Told) -> None:
		if isinstance(told, to_hub.Context):
			measured.append(told)

	session.happened.connect(on_happened)
	session.measure()
	assert not ran
	session.transcript = str(tmp_path / "s1.jsonl")
	session.measure()
	eventually(lambda: measured, "the context to be measured")
	assert (measured[0].used, measured[0].window, measured[0].mcp_deferred) == (1200, 200_000, ["mcp__a__b"])
	argv = ran[0]
	assert argv[argv.index("--resume"):][:4] == ["--resume", "s1", "--fork-session", "--no-session-persistence"]
	assert "--settings" in argv and "--remote-control" not in argv
	assert json.loads(seen.read_text(encoding="utf-8"))["request"]["subtype"] == "get_context_usage"


def test_a_session_dropped_while_a_thread_of_its_own_runs_is_kept_until_that_thread_ended(app: QApplication) -> None:
	dropped, done = QObject(), threading.Event()
	work(dropped, done.wait, "turn")
	(running,) = HELD[dropped]
	kept = weakref.ref(dropped)
	del dropped
	assert kept()

	done.set()
	running.join()
	work(QObject(), done.wait, "turn")
	assert not kept()


def test_a_terminal_that_ends_by_itself_is_told(app: QApplication, session: RemoteSession) -> None:
	died: list[Session] = []

	def on_happened(dying: Session, told: Told) -> None:
		if isinstance(told, to_hub.Died):
			died.append(dying)

	session.happened.connect(on_happened)
	FakePty.spawned[-1].output.put(None)
	eventually(lambda: died, "the session to die")
	assert died == [session]


@pytest.mark.usefixtures("session_files")
def test_a_real_pseudo_terminal_runs_the_session_through_cmd_and_takes_what_is_typed(
	app: QApplication, server: HookServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	""" Through pywinpty and cmd.exe as the app runs them, with a script in place of `claude`. """
	monkeypatch.setattr(session_module, "COMMAND", (sys.executable, str(FAKE_REMOTE_CLAUDE)))
	session = RemoteSession(Conversation("c1"), Account("test", tmp_path / "config"), server.url, "http://127.0.0.1:2", Config.load())
	try:
		eventually(session.started.is_set, "the session to start")
		assert session.link == "https://claude.ai/code/session_01Real"
		session.send("bonjour, ça va ?")
		eventually(lambda: "Typed: bonjour, ça va ?" in session.text(), "the message to be typed")
	finally:
		session.close()
	# Its sockets closed with it, not left to the garbage collector: pywinpty forgets its descriptor once it closed them
	eventually(lambda: session.pty.fd == -1, "the terminal's sockets to be closed")


@pytest.mark.parametrize("wait_s", [0.2])
def test_a_permission_request_that_waited_as_long_as_the_config_permits_is_left_to_the_dialog_of_claude_code(
	app: QApplication, server: HookServer, session: RemoteSession,
) -> None:
	expired: list[str] = []

	def on_happened(_session: Session, told: Told) -> None:
		if isinstance(told, to_hub.Expired):
			expired.append(told.request)

	session.happened.connect(on_happened)
	with ThreadPoolExecutor() as pool:
		reply = pool.submit(post_permission_request, server)
		eventually(lambda: reply.done() and expired, "the request to expire and the reply")
	assert reply.result() == {}
	assert not session.requests
	assert not session.waits


def test_a_command_goes_to_the_background_on_the_key_of_claude_code(app: QApplication, session: RemoteSession) -> None:
	eventually(session.started.is_set, "the session to start")
	session.background()
	assert FakePty.spawned[-1].typed == [terminal.BACKGROUND]


def test_a_turn_stops_on_escape_and_a_picture_reaches_the_terminal_as_a_file(
	app: QApplication, session: RemoteSession, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(events, "CAPTURES", tmp_path)
	eventually(session.started.is_set, "the session to start")
	stopped: list[Session] = []
	session.stopped.connect(stopped.append)
	session.stop()
	session.on_hook(event("UserPromptSubmit", prompt="compte jusqu'à 100"))
	session.stop()
	assert stopped == [session]
	assert not session.busy

	session.send("Et ça ?", [("image/png", base64.b64encode(b"png").decode())])
	picture = next(tmp_path.glob("pasted-*.png"))
	assert picture.read_bytes() == b"png"
	assert FakePty.spawned[-1].typed == [terminal.ESCAPE, f"Et ça ? (pictures: {picture})"]


@pytest.mark.usefixtures("session_files")
def test_a_prompt_sent_while_the_session_starts_is_typed_once_it_is_ready(
	app: QApplication, server: HookServer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	""" As a phone's prompt to a conversation whose Claude Code the hub just had start. """
	monkeypatch.setattr(remote_module, "PtyProcess", FakePty)
	monkeypatch.setattr(remote_module, "READY_POLL_MS", 10)
	monkeypatch.setattr(stp, "kill_process_tree", kill_nothing)
	account = Account("default", tmp_path / "config")
	session = RemoteSession(Conversation("c1"), account, server.url, "http://127.0.0.1:2", Config.load())
	try:
		session.send("Bonjour")
		assert session.occupied
		assert FakePty.spawned[-1].typed == []
		FakePty.spawned[-1].output.put(READY)
		eventually(lambda: FakePty.spawned[-1].typed == ["Bonjour", "\r"], "the prompt to be typed")
	finally:
		session.close()
		FakePty.spawned[-1].output.put(None)


def test_her_tool_calls_reach_the_hub_with_the_pictures_they_returned_and_the_error_of_those_that_failed(
	app: QApplication, session: RemoteSession, told: list[Told],
) -> None:
	shot = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBO"}}]
	call: dict[str, object] = {"tool_name": "mcp__clairechan__screenshot", "tool_input": {}, "tool_use_id": "t1"}
	session.on_hook(event("PreToolUse", **call))
	session.on_hook(event("PostToolUse", **call, tool_response=shot))
	session.on_hook(event("PostToolUse", tool_name="Read", tool_input={}, tool_use_id="t2", tool_response={"type": "text"}))
	session.on_hook(event("PostToolUseFailure", tool_name="Bash", tool_use_id="t3", error="Exit code 1"))
	assert told == [
		to_hub.Tool(tool="mcp__clairechan__screenshot", input={}, use="t1"),
		to_hub.Result(use="t1", failed=False, text="", images=[to_runner.Picture(type="image/png", data="iVBO")]),
		to_hub.Result(use="t3", failed=True, text="Exit code 1", images=[]),
	]


def test_what_she_says_between_tool_calls_reaches_the_hub_once_each_message_is_written(
	app: QApplication, session: RemoteSession, told: list[Told],
) -> None:
	session.on_hook(event("MessageDisplay", message_id="m1", delta="Je regarde ", final=False))
	assert not told
	session.on_hook(event("MessageDisplay", message_id="m1", delta="le code.", final=True))
	assert told == [to_hub.Said(text="Je regarde le code.")]


def test_a_compaction_asked_for_ends_its_turn_on_the_hub_and_one_claude_code_makes_alone_tells_nothing(
	app: QApplication, session: RemoteSession, told: list[Told],
) -> None:
	session.on_hook(event("PostCompact", trigger="auto", compact_summary="Résumé"))
	assert not told
	session.on_hook(event("PostCompact", trigger="manual", compact_summary="Résumé"))
	assert told == [to_hub.Reply(text=COMPACTED)]


def test_a_turn_that_failed_tells_the_hub_its_error(app: QApplication, session: RemoteSession, told: list[Told]) -> None:
	session.on_hook(event("StopFailure", error="rate_limit"))
	assert told == [to_hub.Failed(text="rate_limit")]


def write_transcript(path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" A transcript whose last turn used a model other than the one before, ended by its duration. """
	monkeypatch.setattr(transcripts, "TAIL_BYTES", 50)
	used = {"input_tokens": 3, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 500, "output_tokens": 40}
	rows: list[JsonDict] = [
		{"type": "user", "message": {"content": "Avant"}},
		{"type": "assistant", "message": {"id": "m0", "model": "claude-opus-5-5", "usage": used, "content": []}},
		{"type": "user", "message": {"content": "Bonjour"}},
		{"type": "assistant", "message": {"id": "m1", "model": "claude-haiku-5-5", "usage": used, "content": []}},
		{"type": "system", "subtype": "turn_duration", "durationMs": 1500},
	]
	path.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
	return path


def test_a_turn_tells_the_hub_its_steps_in_order_then_what_it_used_and_where_it_ended_which_a_thread_read(
	app: QApplication, session: RemoteSession, told: list[Told], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	site = tmp_path / "site"
	site.mkdir()
	subprocess.run(["git", "init", "-q", "-b", "feat/menu", str(site)], check=True)
	transcript = write_transcript(tmp_path / "c1.jsonl", monkeypatch)
	call: dict[str, object] = {"tool_name": "Bash", "tool_input": {"command": "ls"}, "tool_use_id": "t1"}
	session.hub_listens = True
	session.on_hook(event("UserPromptSubmit", prompt="Bonjour"))
	session.on_hook(event("PreToolUse", **call))
	session.on_hook(event("PostToolUseFailure", **call, error="Exit code 1"))
	session.on_hook(event("MessageDisplay", message_id="m1", delta="Voilà.", final=True))
	session.on_hook(event("Stop", cwd=str(site), last_assistant_message="Salut", transcript_path=str(transcript)))
	join_turns()
	# The thread only read: the Qt thread, which owns the session, has not applied it yet
	steps = [to_hub.Tool, to_hub.Result, to_hub.Said, to_hub.Reply]
	assert ([type(item) for item in told], session.context) == (steps, 0)

	eventually(lambda: len(told) == 6, "the turn to be read")
	used, place = told[4], told[5]
	assert isinstance(used, to_hub.Usage) and isinstance(place, to_hub.Place)
	assert (used.cache_read, used.steps, used.context, used.model, used.account) == (9000, 1, 9503, "claude-haiku-5-5", "test")
	assert (place.cwd, place.branch, place.model) == (site.as_posix(), "feat/menu", "claude-haiku-5-5")
	assert (session.model, session.context) == ("claude-haiku-5-5", 9503)


def test_a_turn_is_read_only_while_the_hub_listens_and_the_limits_once_for_each_account_in_a_while(
	app: QApplication, session: RemoteSession, told: list[Told], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	read: list[str] = []

	def full_week(_flags: int, *, env: dict[str, str]) -> PlanUsage:
		read.append(env[CONFIG_VAR])
		return PlanUsage(Limit(40), Limit(100))

	monkeypatch.setattr(turns.panels, "plan_usage", full_week)
	monkeypatch.setattr(turns, "LIMITS_READ", {})
	transcript = write_transcript(tmp_path / "c1.jsonl", monkeypatch)
	session.account = Account("second", tmp_path / "second")

	def end_turn() -> None:
		session.on_hook(event("Stop", cwd=str(tmp_path), last_assistant_message="Salut", transcript_path=str(transcript)))
		join_turns()

	end_turn()
	assert ([type(item) for item in told], read) == ([to_hub.Reply], [])

	session.hub_listens = True
	end_turn()
	end_turn()
	eventually(lambda: sum(isinstance(item, to_hub.Place) for item in told) == 2, "the turns to be read")
	limits = [item for item in told if isinstance(item, to_hub.Limits)]
	assert limits == [to_hub.Limits(used={"five_hour": 0.4, "seven_day": 1.0}, allowed=False, account="second")]
	assert read == [str(tmp_path / "second")]


def test_a_turn_whose_plan_limits_take_too_long_to_read_still_tells_what_it_used(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	def too_long(*_flags: int, **_how: object) -> PlanUsage:
		raise subprocess.TimeoutExpired("claude", 90)

	monkeypatch.setattr(turns.panels, "plan_usage", too_long)
	transcript = write_transcript(tmp_path / "c1.jsonl", monkeypatch)
	read = turns.read(tmp_path, transcript, limits_of=Account("second", tmp_path / "second"))
	assert (read.model, read.context, read.limits) == ("claude-haiku-5-5", 9503, None)

