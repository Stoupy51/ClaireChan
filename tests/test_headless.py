""" A headless turn of the PC end to end: the real core, session, hook server and hub bridge on a `fake_claude.py`.

They pin what her face and the hub are told of a turn, so that a change of the engine under them shows. """
# Imports
import json
import sys
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, replace
from pathlib import Path
from types import SimpleNamespace

import pytest
import recording
from pc_core import Peer, Stub
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from test_mcp import post, wait_for
from test_session import kept_hook_server, kill
from waiting import eventually

import clairechan.app.core as app_module
import clairechan.app.permissions as permissions_module
import clairechan.engines.codex_process as codex_module
from clairechan.app.hub_link.link import HubLink
from clairechan.app.sessions import cut, session as session_module
from clairechan.app.sessions.mcp_server import ActionServer
from clairechan.app.sessions.stream import UNANSWERED, StreamSession
from clairechan.claude_code import hooks, stream
from clairechan.config import Config
from clairechan.conversations import usage_log
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.registry import Conversation, Registry
from clairechan.face.actions import tools
from clairechan.hub_protocol import events as agent_events, shell_tasks, to_hub, to_runner
from clairechan.hub_protocol.handoff import told_again
from clairechan.link import Link, Reply, to_core, to_face
from clairechan.voice.correction import Corrector

# Constants
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_claude.py")


# Classes
@dataclass(frozen=True)
class Headless:
	""" The core and what it told her face and the hub, with the file the fake Claude Code echoes what it is sent to. """
	core: app_module.Core
	peer: Peer
	hub: HubLink
	frames: list[JsonDict]
	seen: Path

	@property
	def conversation(self) -> Conversation:
		return self.core.registry.current()

	@property
	def session(self) -> StreamSession:
		session = self.core.sessions[self.conversation.id]
		assert isinstance(session, StreamSession)
		return session

	def told(self) -> list[str]:
		""" What the hub was told, one word or two for each message. """
		return [summary(frame) for frame in self.frames]

	def sent(self) -> list[JsonDict]:
		""" The lines the sessions wrote to Claude Code. """
		return [json.loads(line) for line in self.seen.read_text(encoding="utf-8").splitlines()] if self.seen.exists() else []

	def starts(self) -> list[list[str]]:
		""" The options of each Claude Code started. """
		file = self.seen.with_suffix(".argv")
		return [json.loads(line) for line in file.read_text(encoding="utf-8").splitlines()] if file.exists() else []


# Functions
def summary(frame: JsonDict) -> str:
	if frame["kind"] != "event":
		return str(frame["kind"])
	event = frame["event"]
	return " ".join(str(event[key]) for key in ("kind", "tool", "text", "request") if key in event)


@pytest.fixture
def headless(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_files: None,
) -> Iterator[Headless]:
	seen = tmp_path / "seen.jsonl"
	monkeypatch.setattr(session_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(seen)))
	monkeypatch.setattr(stream, "SEEN", tmp_path / "stream_lines.json")
	monkeypatch.setattr(agent_events, "HOME", tmp_path / "home")
	# How far a turn is would be told or not by how long the test takes
	monkeypatch.setattr(shell_tasks, "SETTLE_S", 3600)
	peer = Peer()
	for module in (app_module, app_module.desktop, permissions_module, cut):
		monkeypatch.setattr(module, "PEER", peer)
	monkeypatch.setattr(app_module, "Registry", lambda: Registry(tmp_path / "conversations.json", tmp_path / "session_id"))
	pool = Pool([Account("perso", tmp_path / "perso"), Account("pro", tmp_path / "pro")])
	monkeypatch.setattr(app_module, "Pool", SimpleNamespace(load=lambda: pool))

	link = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path)
	frames: list[JsonDict] = []

	def send(message: to_hub.Frame) -> None:
		text = to_hub.ENCODER.encode(message).decode()
		recording.RECORDER.wire(recording.RUNNER_TO_HUB, text)
		frames.append(json.loads(text))

	def copy_later(_conversation: str, _transcript: Path, _cwd: str = "") -> None:
		""" Stands in for the copy of the transcript to the hub, which waits for the hub to hold what it sent. """

	monkeypatch.setattr(link, "send", send)
	monkeypatch.setattr(link, "copy_later", copy_later)
	listener = SimpleNamespace(config=Config.load(), corrector=Corrector())
	hooks = kept_hook_server()
	core = app_module.Core(Stub(), hooks, Stub(), listener, Stub(), link, StreamSession)  # type: ignore[arg-type]
	yield Headless(core, peer, link, frames, seen)
	core.close()
	# The server outlives the test: a hook Claude Code posts late reaches no core of an ended test
	hooks.posted.disconnect(core.on_hook)
	hooks.thought.disconnect()
	for thread in threading.enumerate():
		if thread.name == "turn":
			thread.join(timeout=10)
	app.processEvents()


def hook_messages(headless: Headless) -> list[to_face.Hook]:
	return [message for message in headless.peer.sent if isinstance(message, to_face.Hook)]


def answers(headless: Headless) -> list[str]:
	""" What the session answered to Claude Code's permission requests, in order. """
	return [row["response"]["response"]["behavior"] for row in headless.sent() if row["type"] == "control_response"]


def kinds(headless: Headless) -> list[type[to_face.ToFace]]:
	return headless.peer.kinds()


def ask_to_write(headless: Headless) -> int:
	""" Has the session ask permission to write a file, and gives the number her face got for the request. """
	headless.core.type("write notes.txt")
	asked = eventually(lambda: [message for message in headless.peer.sent if isinstance(message, to_face.Permission)], "the request")
	return asked[0].request


def phone(headless: Headless, message: to_runner.Message) -> None:
	""" Has the hub tell the core something, as its link relays it. """
	headless.hub.received.emit(message)


def settle(headless: Headless, reply: str) -> None:
	""" Types a prompt and waits for its answer, which Claude Code gives after all it was sent before. """
	headless.core.type(reply)
	eventually(lambda: f"reply Done: {reply}" in headless.told(), f"the answer to {reply}")


def test_a_spoken_turn_reaches_the_hub_once_each_in_order_with_the_tools_of_its_agent(headless: Headless) -> None:
	headless.core.type("tools")
	eventually(lambda: "context" in headless.told(), "what fills the context once the turn ended")
	assert headless.told() == [
		"adopt", "focus", "prompt tools", "session", "limits", "said I run the tests.", "tool Bash", "tool Agent", "tool Read",
		"said The tests pass.", "usage", "place", "reply The tests pass.", "context",
	]


def test_her_face_follows_each_hook_of_the_turn_her_voice_started(headless: Headless) -> None:
	headless.core.type("tools")
	eventually(lambda: "context" in headless.told(), "what fills the context once the turn ended")
	assert [type(message.event) for message in hook_messages(headless)] == [
		hooks.UserPromptSubmit, hooks.MessageDisplay, hooks.PreToolUse, hooks.PostToolUse, hooks.PreToolUse, hooks.SubagentStart,
		hooks.PreToolUse, hooks.PostToolUse, hooks.SubagentStop, hooks.PostToolUse, hooks.Stop,
	]
	assert set(kinds(headless)) == {to_face.Hook}


def shown(headless: Headless) -> list[str]:
	""" The texts of the running turn her face was given for her bubble. """
	return [message.event.delta for message in hook_messages(headless) if isinstance(message.event, hooks.MessageDisplay)]


def test_a_note_written_before_a_tool_call_reaches_the_hub_and_her_face_once_and_reasoning_the_hub_alone(headless: Headless) -> None:
	settle(headless, "note")
	texts = [line for line in headless.told() if line.startswith(("said", "thought"))]
	assert texts == ["thought I should run it.", "said One command left.", "said Done: note"]
	assert shown(headless) == ["One command left."]


def test_a_turn_the_phone_sent_is_told_to_the_hub_without_its_prompt_and_not_to_her_face(headless: Headless) -> None:
	phone(headless, to_runner.Prompt(conversation="phone", text="tools"))
	eventually(lambda: "reply The tests pass." in headless.told(), "the reply")
	told = headless.told()
	assert "prompt tools" not in told
	assert told[:2] == ["session", "limits"]
	assert headless.peer.sent == []


def test_a_verdict_from_her_face_lets_the_tool_run(headless: Headless) -> None:
	number = ask_to_write(headless)
	assert headless.peer.sent[-1] == to_face.Permission(request=number, tool="Write", input={"file_path": "notes.txt"}, title="")
	headless.core.on_message(to_core.Verdict(request=number, allowed=True))
	eventually(lambda: "reply Written." in headless.told(), "the tool to run")
	assert answers(headless) == ["allow"]
	told = headless.told()
	assert told[told.index("prompt write notes.txt"):told.index("reply Written.") + 1] == [
		"prompt write notes.txt", "session", "tool Write", "asked Write r1", "answered r1", "place", "reply Written.",
	]


def test_a_verdict_from_the_phone_refuses_the_tool_and_has_her_face_stop_asking(headless: Headless) -> None:
	number = ask_to_write(headless)
	phone(headless, to_runner.Verdict(conversation=headless.conversation.id, request="r1", allowed=False))
	eventually(lambda: "reply Not written." in headless.told(), "the tool to be refused")
	assert answers(headless) == ["deny"]
	assert to_face.Settled(request=number) in headless.peer.sent
	assert to_face.PermissionExpired not in kinds(headless)


def test_a_request_nobody_answers_in_time_stays_refused_whoever_answers_after(headless: Headless) -> None:
	headless.core.listener.config = replace(headless.core.listener.config, permission_wait_s=0.3)
	headless.core.on_message(to_core.RestartSession())
	number = ask_to_write(headless)
	eventually(lambda: "expired r1" in headless.told(), "the request to expire")
	assert to_face.PermissionExpired(request=number) in headless.peer.sent
	phone(headless, to_runner.Verdict(conversation=headless.conversation.id, request="r1", allowed=True))
	headless.core.on_message(to_core.Verdict(request=number, allowed=True))
	settle(headless, "hello")
	assert answers(headless) == ["deny"]
	refusal = next(row for row in headless.sent() if row["type"] == "control_response")
	assert refusal["response"]["response"]["message"] == UNANSWERED


def test_a_verdict_for_a_request_of_a_process_a_restart_replaced_reaches_nothing(headless: Headless) -> None:
	number = ask_to_write(headless)
	headless.core.on_message(to_core.RestartSession())
	assert to_face.PermissionExpired(request=number) in headless.peer.sent
	eventually(lambda: len(headless.starts()) == 2, "Claude Code to start again")
	headless.core.on_message(to_core.Verdict(request=number, allowed=True))
	phone(headless, to_runner.Verdict(conversation=headless.conversation.id, request="r1", allowed=True))
	settle(headless, "hello")
	assert answers(headless) == []
	told = headless.told()
	assert "died" in told
	assert told.count("expired r1") == 1


def test_stopping_a_turn_ends_it_on_the_hub_and_on_her_face_and_keeps_the_session(headless: Headless) -> None:
	headless.core.type("work")
	eventually(lambda: headless.session.busy, "the turn to start")
	headless.core.on_message(to_core.Interrupt())
	eventually(lambda: to_face.Stopped in kinds(headless), "the turn to stop")
	eventually(lambda: "context" in headless.told(), "what fills the context once the turn stopped")
	told = headless.told()
	assert told[told.index("place"):] == ["place", "failed Stopped.", "context"]
	assert not headless.session.busy
	subtypes = [row["request"]["subtype"] for row in headless.sent() if row["type"] == "control_request"]
	assert subtypes == ["interrupt", "get_context_usage"]
	settle(headless, "again")
	assert len(headless.starts()) == 1


def test_a_command_left_to_run_from_the_phone_lets_the_turn_go_on(headless: Headless) -> None:
	headless.core.type("work")
	eventually(lambda: headless.session.busy, "the turn to start")
	phone(headless, to_runner.Background(conversation=headless.conversation.id))
	eventually(lambda: "reply Went on." in headless.told(), "the turn to go on")


def test_a_claude_code_that_dies_in_a_turn_ends_it_on_the_hub_and_starts_again_on_the_same_session(headless: Headless) -> None:
	headless.core.type("work")
	eventually(lambda: headless.session.busy, "the turn to start")
	dying = headless.session
	dying.started_at -= cut.SESSION_RETRY_S
	kill(dying)
	eventually(lambda: to_face.SessionLost in kinds(headless), "Claude Code to start again")
	assert "died" in headless.told()
	assert headless.session is not dying
	eventually(lambda: len(headless.starts()) == 2, "the new Claude Code to start")
	assert headless.starts()[1][headless.starts()[1].index("--resume") + 1] == headless.conversation.id
	eventually(lambda: f"reply Done: {told_again(['work'])}" in headless.told(), "the turn it cut to go on")


def test_a_restart_resumes_the_session_without_telling_the_hub_of_a_new_one(headless: Headless) -> None:
	settle(headless, "hello")
	headless.core.on_message(to_core.RestartSession())
	eventually(lambda: len(headless.starts()) == 2, "Claude Code to start again")
	assert headless.starts()[1][headless.starts()[1].index("--resume") + 1] == headless.conversation.id
	settle(headless, "again")
	assert headless.told().count("session") == 1


def test_a_compaction_the_phone_asked_for_ends_on_the_hub_without_a_prompt_and_frees_the_session(headless: Headless) -> None:
	phone(headless, to_runner.Prompt(conversation=headless.conversation.id, text="/compact"))
	eventually(lambda: "reply Conversation compacted." in headless.told(), "the compaction to end")
	assert "prompt /compact" not in headless.told()
	assert headless.core.hub
	assert headless.core.hub.from_hub[headless.conversation.id] == []
	assert not headless.session.occupied
	assert [type(message.event) for message in hook_messages(headless)] == [hooks.PreCompact, hooks.PostCompact]


@pytest.mark.parametrize(("name", "arguments"), [("child_session", {"model": "opus"}), ("dream", {})])
def test_her_face_is_asked_for_a_sister_on_the_account_picked_on_the_hub(
	headless: Headless, monkeypatch: pytest.MonkeyPatch, name: str, arguments: dict[str, object],
) -> None:
	core = headless.core
	core.tools = ActionServer(Link())
	core.tools.core = core
	core.pool.accounts.append(Account("max", headless.seen.parent / "max"))
	core.pool.preferred = "max"
	asked: list[object] = []

	def call(_name: str, args: dict[str, object]) -> dict[str, object]:
		asked.append(args["account"])
		return {}

	monkeypatch.setattr(core.tools, "call", call)
	core.tools.dispatch(name, arguments, headless.conversation.id)
	assert asked == ["max"]


def test_a_sister_starts_another_on_the_account_picked_on_the_hub_without_waking_the_assistant(
	headless: Headless, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core = headless.core
	core.tools = ActionServer(Link())
	core.tools.core = core
	core.tools.offer({"child": tools.listed(child=True)})
	core.pool.accounts.append(Account("max", headless.seen.parent / "max"))
	core.pool.preferred = "max"
	asked: list[dict[str, object]] = []

	def call(_name: str, args: dict[str, object]) -> dict[str, object]:
		asked.append(args)
		return {}

	monkeypatch.setattr(core.tools, "call", call)
	params = {"name": "child_session", "arguments": {"name": "tests", "model": "opus", "wake": "true"}}
	with ThreadPoolExecutor() as pool:
		wait_for(pool.submit(post, core.tools.urls["child"], "tools/call", params))
		refused = wait_for(pool.submit(
			post, core.tools.urls["child"], "tools/call", {"name": "child_session", "arguments": {"model": "gpt-6.3-astra"}},
		))
	assert [(args["name"], args["account"], args["wake"]) for args in asked] == [("tests", "max", "false")]
	assert "Only a conversation of the user" in refused["error"]["message"]


def test_a_sister_asked_aloud_is_told_the_account_picked_on_the_hub(headless: Headless) -> None:
	headless.core.pool.accounts.append(Account("max", headless.seen.parent / "max"))
	headless.core.pool.preferred = "max"
	headless.core.on_message(to_core.Converse(ask=7, op="sister_account"))
	eventually(lambda: any(isinstance(message, Reply) and message.text == "max" for message in headless.peer.sent), "the account")


@pytest.fixture
def codex(headless: Headless, monkeypatch: pytest.MonkeyPatch) -> Headless:
	core = headless.core
	core.tools = ActionServer(Link())
	core.tools.core = core
	names = ("compact", "context", "plan_usage", "model", "stop_all", "agent_progress")
	core.tools.offer({"main": [{"name": name} for name in names], "child": []})
	core.pool.accounts.append(Account("plus", headless.seen.parent, engine="codex"))
	headless.conversation.model = "gpt-6.3-astra"
	command = (sys.executable, str(Path(__file__).with_name("fake_codex.py")), str(headless.seen))
	monkeypatch.setattr(codex_module, "COMMAND", command)
	monkeypatch.setattr(usage_log, "USAGE_LOG", headless.seen.parent / "usage.jsonl")
	return headless


def session_call(session: StreamSession, name: str, **arguments: str) -> str:
	with ThreadPoolExecutor() as pool:
		params = {"name": name, "arguments": arguments}
		reply = wait_for(pool.submit(post, session.tools_url, "tools/call", params))
	return str(reply["result"]["content"][0]["text"])


def test_codex_usage_stays_with_the_caller_after_a_focus_change(codex: Headless) -> None:
	codex.core.type("Hello")
	eventually(lambda: "reply Codex: Hello" in codex.told(), "the context measurement")
	session = codex.session
	codex.core.registry.add("Other")
	assert "15985 / 258400" in session_call(session, "context")
	assert "five_hour: 37%" in session_call(session, "plan_usage")


def test_her_face_shows_what_codex_says_during_a_turn(codex: Headless) -> None:
	codex.core.type("Hello")
	eventually(lambda: "reply Codex: Hello" in codex.told(), "the reply")
	assert shown(codex) == ["Je regarde."]
	assert codex.told().count("said Je regarde.") == 1


def test_a_background_model_change_and_stop_only_affect_the_caller(codex: Headless) -> None:
	codex.core.type("work")
	session = codex.session
	eventually(lambda: session.busy, "the running request")
	other = codex.core.registry.add("Other")
	assert "confirmation" in session_call(session, "model", model="opus")
	codex.core.on_message(to_core.ConfirmModel(conversation=session.conversation.id, model="opus"))
	assert session.conversation.model == "opus" and not other.model

	session_call(session, "stop_all")
	eventually(lambda: not session.occupied, "the caller to stop")
	assert codex.core.registry.current() == other


def test_a_codex_sister_reports_its_tools_and_cumulative_usage(codex: Headless) -> None:
	parent = codex.conversation
	codex.core.focused()
	caller = codex.session
	child = codex.core.registry.add("Review")
	child.parent, child.model = parent.id, parent.model
	session = codex.core.focused()
	eventually(session.started.is_set, "the sister to start")
	codex.core.on_happened(session, to_hub.Tool(tool="shell", input={}))
	progress = session_call(caller, "agent_progress")
	assert "Review" in progress and "shell" in progress
	assert not codex.core.sisters.progress(child.id)

	for size in (45, 28):
		codex.core.on_happened(session, to_hub.Usage(model=child.model, context=size, input=8, cache_read=3, output=2))
	row, = usage_log.for_hub()
	assert (row.turns, row.peak_context, row.input, row.cache_read, row.output) == (2, 45, 16, 6, 4)
	codex.core.on_happened(session, to_hub.Usage(model="gpt-6.2-sol", context=50, input=9))
	assert {row.model: row.input for row in usage_log.for_hub()} == {child.model: 16, "gpt-6.2-sol": 9}


def test_codex_compacts_the_calling_thread_after_answering(codex: Headless) -> None:
	headless, core = codex, codex.core
	core.type("push")
	eventually(lambda: core.permissions.open, "Codex to pause for approval")

	for _ in range(2):
		reply = post(headless.session.tools_url, "tools/call", {"name": "compact"})
		assert not reply["result"]["isError"]
	core.permissions.answer(next(iter(core.permissions.open)), allowed=False)
	eventually(lambda: "reply Conversation compacted." in headless.told(), "the compaction to finish")

	assert [type(frame.event) for frame in hook_messages(headless)][-3:] == [hooks.Stop, hooks.PreCompact, hooks.PostCompact]
	assert [row["params"] for row in headless.sent() if row.get("method") == "thread/compact/start"] == [{"threadId": "th1"}]
	assert not headless.session.occupied


def test_a_turn_that_fails_on_the_limits_goes_on_with_the_next_account(headless: Headless) -> None:
	headless.core.type("limit")
	again = told_again(["limit"])
	eventually(lambda: f"reply Done: {again}" in headless.told(), "the conversation to go on")
	assert to_face.AccountSwitched(account="pro") in headless.peer.sent
	assert headless.conversation.account == "pro"
	assert headless.session.account.name == "pro"
	assert "failed rate_limit" in headless.told()
	sessions = [frame["event"] for frame in headless.frames if frame["kind"] == "event" and frame["event"]["kind"] == "session"]
	assert [session["account"] for session in sessions] == ["perso", "pro"]
	assert [row["message"]["content"] for row in headless.sent() if row["type"] == "user"] == ["limit", again]
	assert headless.starts()[1][headless.starts()[1].index("--resume") + 1] == headless.conversation.id

