""" Her conversations, the accounts they run on, and the core that routes their events and switches their account. """
# Imports
import json
import os
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest
from claude_hooks import event
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict

import clairechan.app.core as app_module
import clairechan.app.permissions as permissions_module
from clairechan import claude_code, matrix
from clairechan.app.sessions import session
from clairechan.claude_code import hooks, mcp_servers, stream, transcripts
from clairechan.config import Config
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.registry import Conversation, Registry
from clairechan.face import actions
from clairechan.face.actions.everyday import alarms
from clairechan.link import to_core, to_face


# Classes
class Peer(QObject):
	""" Stands in for the link to her face, keeping what the core sends. """
	received = Signal(object)

	def __init__(self) -> None:
		super().__init__()
		self.sent: list[to_face.ToFace] = []

	def send(self, message: to_face.ToFace) -> None:
		self.sent.append(message)

	def kinds(self) -> list[type[to_face.ToFace]]:
		return [type(message) for message in self.sent]


class FakeSession(QObject):
	""" Stands in for a session, keeping the prompts and answers it is sent. """
	asked = Signal(object, str, str, dict)
	expired = Signal(object, str)
	limited = Signal(object, dict, bool)
	died = Signal(object)
	stopped = Signal(object)
	spent = Signal(object, object)
	measured = Signal(object, dict)
	stuck = Signal(object, str)
	loaded = Signal(object, object)
	terminal: bool = False

	def __init__(self, conversation: Conversation, account: Account, *_args: object) -> None:
		super().__init__()
		self.conversation, self.account = conversation, account
		self.busy = self.taking = False
		self.sent: list[str] = []
		self.answers: list[tuple[str, bool | None]] = []
		self.closed = False
		self.stops = 0
		self.started_at = 0.0
		self.active_at = time.monotonic()

	@property
	def occupied(self) -> bool:
		return self.busy or self.taking

	def send(self, prompt: str, _images: object = ()) -> None:
		self.sent.append(prompt)
		self.taking = True

	def answer(self, request: str, _tool_input: JsonDict, allowed: bool | None) -> None:
		self.answers.append((request, allowed))

	def on_hook(self, event: hooks.Event) -> None:
		self.busy, self.taking = isinstance(event, hooks.UserPromptSubmit), False

	def stop(self) -> None:
		self.stops += 1

	def close(self) -> None:
		self.closed = True

	def restart(self, _config: Config) -> None:
		pass


class Stub(QObject):
	""" Stands in for her face, the hook and tool servers, her ears and her voice, which these tests do not use. """
	posted = Signal(str, object)
	urls: ClassVar[dict[str, str]] = {"main": "http://127.0.0.1:2/main", "child": "http://127.0.0.1:2/child"}
	url: str = "http://127.0.0.1:1"

	def __init__(self) -> None:
		super().__init__()
		self.config = Config.load()
		self.applied = 0

	def apply_changes(self) -> None:
		self.applied += 1

	def offer(self, _tools: JsonDict) -> list[str]:
		""" Every session holds a stream, told its tools changed. """
		return []


# Functions
def test_the_conversation_of_an_older_app_is_kept_and_new_ones_are_found_by_number_or_title(tmp_path: Path) -> None:
	session_id = tmp_path / "session_id"
	session_id.write_text("old", encoding="utf-8")
	registry = Registry(tmp_path / "conversations.json", session_id)
	assert registry.current() == Conversation("old", session="old", updated=registry.current().updated)

	tests = registry.add("les tests de l'appli")
	assert registry.current() is tests
	assert not session_id.exists()
	registry.add("la météo")
	assert registry.find("2") is tests
	assert registry.find("Les Tests") is tests
	assert registry.find("les testes de l'appli") is tests
	assert registry.find("cuisine") is None
	assert registry.listing() == "1. la météo (current)\n2. les tests de l'appli\n3. New conversation"

	registry.focus(registry.conversations[2])
	reloaded = Registry(tmp_path / "conversations.json", session_id)
	assert reloaded.current().id == "old"
	assert session_id.read_text(encoding="utf-8") == "old"


def test_the_accounts_are_read_from_their_file_or_default_to_the_one_of_claude_code(tmp_path: Path) -> None:
	assert Pool.load(tmp_path / "none.toml").accounts == [Account("default")]
	file = tmp_path / "accounts.toml"
	file.write_text(
		'[[account]]\nname = "perso"\ntoken_file = "~/perso.token"\n\n[[account]]\nname = "pro"\nconfig = "C:/claude-pro"\n',
		encoding="utf-8",
	)
	assert Pool.load(file).accounts == [Account("perso", token=Path.home() / "perso.token"), Account("pro", Path("C:/claude-pro"))]

	token = tmp_path / "pro.token"
	token.write_text("sk-ant-oat-test\n", encoding="utf-8")
	assert claude_code.environment(Path("C:/claude-pro"), token)[claude_code.TOKEN_VAR] == "sk-ant-oat-test"
	assert claude_code.environment(Path("C:/claude-pro"))[claude_code.CONFIG_VAR] == str(Path("C:/claude-pro"))


def test_a_key_a_newer_version_wrote_does_not_set_the_conversations_aside(tmp_path: Path) -> None:
	file = tmp_path / "conversations.json"
	file.write_text(
		'{"focused": "b", "conversations": [{"id": "a", "colour": "blue"}, {"id": "b", "title": "two", "colour": "red"}]}',
		encoding="utf-8",
	)
	registry = Registry(file, tmp_path / "session_id")
	assert [conversation.id for conversation in registry.conversations] == ["a", "b"]
	assert registry.current().title == "two"
	assert not (tmp_path / "conversations.broken").exists()


def test_a_file_of_conversations_written_before_is_loaded_and_written_back_as_it_was(tmp_path: Path) -> None:
	written = (
		'{"focused": "b", "conversations": [{"id": "a", "title": "one", "session": "s1", "account": "perso", "updated": 5.5, '
		'"cwd": "D:/dev", "model": "opus", "effort": "high"}, {"id": "b", "title": "", "session": "", "account": "default", '
		'"updated": 0.0, "cwd": "", "model": "", "effort": ""}]}'
	)
	file = tmp_path / "conversations.json"
	file.write_text(written, encoding="utf-8")
	registry = Registry(file, tmp_path / "session_id")
	assert registry.conversations[0] == Conversation(
		"a", title="one", session="s1", account="perso", updated=5.5, cwd="D:/dev", model="opus", effort="high",
	)
	assert registry.current().id == "b"

	registry.save()
	assert json.loads(file.read_text(encoding="utf-8")) == json.loads(written)


def test_a_pending_timer_is_kept_as_a_pair_of_its_time_and_what_it_is_for(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(alarms, "PENDING", tmp_path / "alarms.json")
	due = time.time() + 1000
	alarms.Alarms().arm(due, "les pâtes")
	assert json.loads(alarms.PENDING.read_text(encoding="utf-8")) == [[due, "les pâtes"]]


def test_a_broken_file_of_conversations_or_an_account_without_a_name_does_not_stop_the_app(tmp_path: Path) -> None:
	file = tmp_path / "conversations.json"
	file.write_text('{"focused": "a", "conversations": [{"id": 5}]}', encoding="utf-8")
	registry = Registry(file, tmp_path / "session_id")
	assert len(registry.conversations) == 1
	assert registry.current().id != "5"
	assert (tmp_path / "conversations.broken").exists()

	accounts = tmp_path / "accounts.toml"
	accounts.write_text('[[account]]\nconfig = "C:/claude-pro"\n\n[[account]]\nname = "perso"\n', encoding="utf-8")
	assert Pool.load(accounts).accounts == [Account("perso")]
	accounts.write_text("[[account]\n", encoding="utf-8")
	assert Pool.load(accounts).accounts == [Account("default")]


def test_an_account_key_of_the_wrong_type_is_logged_with_its_path_and_leaves_the_default_account(
	tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
	accounts = tmp_path / "accounts.toml"
	accounts.write_text('[[account]]\nname = "perso"\n\n[[account]]\nname = "pro"\nengine = 3\n', encoding="utf-8")
	assert Pool.load(accounts).accounts == [Account("default")]
	assert "$.account[1].engine" in caplog.text


def test_an_account_whose_config_or_token_file_is_empty_has_no_path(tmp_path: Path) -> None:
	accounts = tmp_path / "accounts.toml"
	accounts.write_text('[[account]]\nname = "perso"\nconfig = ""\ntoken_file = ""\n', encoding="utf-8")
	assert Pool.load(accounts).accounts == [Account("perso")]


def age(file: Path, seconds: float) -> None:
	""" Dates the file's last change `seconds` back from now. """
	when = time.time() - seconds
	os.utime(file, (when, when))


def test_a_transcript_is_carried_to_another_account_unless_it_holds_a_newer_one(tmp_path: Path) -> None:
	source, target = tmp_path / "a" / "projects", tmp_path / "b" / "projects"
	(source / "D--home" / "abc" / "subagents").mkdir(parents=True)
	(source / "D--home" / "abc.jsonl").write_text("first", encoding="utf-8")
	(source / "D--home" / "abc" / "subagents" / "agent-1.jsonl").write_text("agent", encoding="utf-8")
	age(source / "D--home" / "abc.jsonl", 60)
	transcripts.carry("abc", source, target)
	assert (target / "D--home" / "abc.jsonl").read_text(encoding="utf-8") == "first"
	assert (target / "D--home" / "abc" / "subagents" / "agent-1.jsonl").exists()

	(target / "D--home" / "abc.jsonl").write_text("newer", encoding="utf-8")
	transcripts.carry("abc", source, target)
	transcripts.carry("other", source, target)
	assert (target / "D--home" / "abc.jsonl").read_text(encoding="utf-8") == "newer"
	assert not (target / "D--home" / "other.jsonl").exists()


def test_a_conversation_back_on_its_first_account_resumes_what_it_wrote_on_the_second(tmp_path: Path) -> None:
	first, second = tmp_path / "a" / "projects", tmp_path / "b" / "projects"
	(first / "D--home").mkdir(parents=True)
	(first / "D--home" / "abc.jsonl").write_text("on A\n", encoding="utf-8")
	age(first / "D--home" / "abc.jsonl", 120)
	transcripts.carry("abc", first, second)
	with (second / "D--home" / "abc.jsonl").open("a", encoding="utf-8") as transcript:
		transcript.write("on B\n")
	age(second / "D--home" / "abc.jsonl", 60)

	transcripts.carry("abc", second, first)
	assert (first / "D--home" / "abc.jsonl").read_text(encoding="utf-8") == "on A\non B\n"


@pytest.fixture
def core(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[app_module.Core, Peer]:
	peer = Peer()
	monkeypatch.setattr(app_module, "PEER", peer)
	monkeypatch.setattr(permissions_module, "PEER", peer)
	monkeypatch.setattr(app_module, "Registry", lambda: Registry(tmp_path / "conversations.json", tmp_path / "session_id"))
	pool = Pool([Account("perso"), Account("pro", tmp_path / "pro")])
	monkeypatch.setattr(app_module, "Pool", SimpleNamespace(load=lambda: pool))
	core = app_module.Core(Stub(), Stub(), Stub(), Stub(), Stub(), engine=FakeSession)  # type: ignore[arg-type]
	return core, peer


def fake(session: object) -> FakeSession:
	assert isinstance(session, FakeSession)
	return session


def test_her_face_follows_the_conversation_her_voice_talks_to_and_hears_when_another_ends(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	first = core_.registry.current()
	core_.type("Range le projet, puis lance les tests.")
	assert first.title == "Range le projet, puis lance les tests"
	assert fake(core_.sessions[first.id]).sent == ["Range le projet, puis lance les tests."]

	assert core_.on_conversation("new", "la météo") == "New conversation: la météo."
	assert peer.sent[-1] == to_face.Focus(busy=False)
	core_.on_hook(first.id, event("Stop", session_id="s1", last_assistant_message="Les tests passent."))
	assert peer.sent[-1] == to_face.Background(title=first.title, reply="Les tests passent.", failed=False)
	assert first.session == "s1"

	core_.on_hook(core_.registry.focused, event("UserPromptSubmit", session_id="s2", prompt="Quel temps ?"))
	assert peer.kinds()[-1] is to_face.Hook
	assert core_.on_conversation("switch", "le projet") == f"Back to {first.title}."
	assert core_.registry.current() is first


def test_the_code_changed_is_reloaded_only_once_no_conversation_runs_a_turn(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	working = core_.registry.current()
	core_.type("Lance les tests.")
	core_.on_conversation("new", "la météo")
	face = core_.face
	assert isinstance(face, Stub)
	core_.on_message(to_core.Free())
	assert face.applied == 0
	core_.on_hook(working.id, event("UserPromptSubmit", session_id="s1", prompt="Lance les tests."))
	core_.on_message(to_core.Free())
	assert face.applied == 0
	core_.on_hook(working.id, event("Stop", session_id="s1", last_assistant_message="Les tests passent."))
	assert face.applied == 1


def test_a_permission_answer_reaches_the_session_that_asked_and_a_late_one_answers_nothing(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	asking = core_.focused()
	core_.on_conversation("new", "")
	core_.permissions.add(asking, "r1", "Write", {"file_path": "a.txt"})
	asked = to_face.Permission(request=1, tool="Write", input={"file_path": "a.txt"}, title="New conversation")
	assert peer.sent[-1] == asked
	core_.permissions.answer(1, allowed=True)
	core_.permissions.answer(1, allowed=False)
	assert fake(asking).answers == [("r1", True)]
	core_.permissions.answer(7, allowed=True)
	assert fake(asking).answers == [("r1", True)]


def told_to_the_hub(core_: app_module.Core) -> list[str]:
	""" Has the hub stand in as a bridge that keeps what it is told of the requests: their events, in order. """
	told: list[str] = []

	def asked(_conversation: object, request: str, *_arguments: object) -> None:
		told.append(f"asked {request}")

	def expired(_conversation: object, request: str) -> None:
		told.append(f"expired {request}")

	core_.permissions.hub = SimpleNamespace(on_asked=asked, on_expired=expired)  # type: ignore[assignment]
	return told


def test_a_permission_her_voice_got_no_answer_to_stays_open_for_the_phone_on_a_pc_with_the_hub(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	told = told_to_the_hub(core_)
	asking = core_.focused()
	core_.permissions.add(asking, "r1", "Bash", {"command": "git push"})
	core_.permissions.answer(1, allowed=None)
	assert fake(asking).answers == []
	assert 1 in core_.permissions.open
	assert to_face.PermissionExpired not in peer.kinds()
	core_.permissions.answer(1, allowed=True)
	assert fake(asking).answers == [("r1", True)]
	assert told == ["asked r1"]


def test_a_permission_her_voice_got_no_answer_to_stays_open_for_a_click_on_a_headless_session_without_the_hub(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	asking = core_.focused()
	core_.permissions.add(asking, "r1", "Bash", {"command": "git push"})
	core_.permissions.answer(1, allowed=None)
	assert fake(asking).answers == []
	assert 1 in core_.permissions.open
	assert to_face.PermissionExpired not in peer.kinds()
	core_.permissions.answer(1, allowed=False)
	assert fake(asking).answers == [("r1", False)]


def test_a_permission_her_voice_got_no_answer_to_goes_to_the_dialog_in_the_remote_control_mode_without_the_hub(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	asking = core_.focused()
	fake(asking).terminal = True
	core_.permissions.add(asking, "r1", "Bash", {"command": "git push"})
	core_.permissions.answer(1, allowed=None)
	assert fake(asking).answers == [("r1", None)]
	assert peer.sent[-1] == to_face.PermissionExpired(request=1, open=True)
	assert not core_.permissions.open
	core_.permissions.answer(1, allowed=True)
	assert fake(asking).answers == [("r1", None)]


def test_a_permission_her_voice_got_no_answer_to_stays_open_in_the_remote_control_mode_with_the_hub(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, _peer = core
	told_to_the_hub(core_)
	asking = core_.focused()
	fake(asking).terminal = True
	core_.permissions.add(asking, "r1", "Bash", {"command": "git push"})
	core_.permissions.answer(1, allowed=None)
	assert fake(asking).answers == [] and 1 in core_.permissions.open


def test_a_permission_number_is_never_given_twice(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	asking = core_.focused()
	core_.permissions.add(asking, "r1", "Write", {"file_path": "a.txt"})
	core_.permissions.expire(asking, "r1")
	core_.permissions.add(asking, "r2", "Bash", {"command": "rm -r build"})
	assert peer.sent[-1] == to_face.Permission(request=2, tool="Bash", input={"command": "rm -r build"}, title="")
	core_.permissions.answer(1, allowed=True)
	assert fake(asking).answers == []
	core_.permissions.answer(2, allowed=False)
	assert fake(asking).answers == [("r2", False)]


@pytest.mark.parametrize("terminal", [False, True], ids=["refused", "left-to-the-dialog"])
def test_a_request_that_waited_as_long_as_permitted_leaves_her_face_and_is_told_to_the_hub(
	core: tuple[app_module.Core, Peer], *, terminal: bool,
) -> None:
	core_, peer = core
	told = told_to_the_hub(core_)
	asking = core_.focused()
	fake(asking).terminal = terminal
	core_.permissions.add(asking, "r1", "Write", {"file_path": "a.txt"})
	core_.permissions.expire(asking, "r1")
	assert peer.sent[-1] == to_face.PermissionExpired(request=1, open=terminal)
	assert told == ["asked r1", "expired r1"]
	assert not core_.permissions.open
	core_.permissions.answer(1, allowed=True)
	assert fake(asking).answers == []


def test_a_face_that_starts_again_is_given_the_requests_still_open_under_their_numbers(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	asking = core_.focused()
	core_.permissions.add(asking, "r1", "Write", {"file_path": "a.txt"})
	core_.permissions.add(asking, "r2", "Bash", {"command": "rm -r build"})
	core_.permissions.answer(1, allowed=True)
	peer.sent.clear()
	core_.permissions.replay()
	assert peer.sent == [to_face.Permission(request=2, tool="Bash", input={"command": "rm -r build"}, title="", open=True)]
	core_.permissions.answer(2, allowed=False)
	assert fake(asking).answers == [("r1", True), ("r2", False)]


def test_a_conversation_that_only_waits_for_a_permission_does_not_hold_back_a_change_of_code(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, _peer = core
	face = core_.face
	assert isinstance(face, Stub)
	asking = fake(core_.focused())
	asking.busy = True
	core_.apply_when_free()
	assert face.applied == 0 and core_.changes_waiting

	core_.permissions.add(asking, "r1", "Write", {"file_path": "a.txt"})  # type: ignore[arg-type]
	core_.apply_when_free()
	assert face.applied == 1 and not core_.changes_waiting

	core_.on_conversation("new", "la météo")
	other = fake(core_.focused())
	other.busy = True
	core_.apply_when_free()
	assert face.applied == 1 and core_.changes_waiting


def test_the_permission_requests_of_a_session_that_ends_leave_her_face(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	conversation = core_.registry.current()
	asking = core_.focused()
	core_.permissions.add(asking, "r1", "Write", {"file_path": "a.txt"})
	core_.on_hook(conversation.id, event("StopFailure", session_id="s1", error="rate_limit"))
	assert to_face.PermissionExpired(request=1) in peer.sent
	assert not core_.permissions.open

	living = core_.focused()
	living.started_at = -app_module.SESSION_RETRY_S
	core_.permissions.add(living, "r2", "Write", {"file_path": "b.txt"})
	core_.on_session_died(living)
	assert to_face.PermissionExpired(request=2) in peer.sent
	assert not core_.permissions.open


def test_stopping_a_headless_conversation_interrupts_its_turn(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	first = core_.focused()
	core_.on_conversation("new", "la météo")
	second = core_.focused()
	core_.on_message(to_core.Interrupt())
	assert (fake(first).stops, fake(second).stops) == (0, 1)


def test_a_conversation_left_aside_closes_after_a_while_without_a_turn(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	left = core_.focused()
	core_.on_conversation("new", "la météo")
	core_.close_idle()
	assert not fake(left).closed
	left.active_at = time.monotonic() - app_module.IDLE_CLOSE_S - 1
	core_.close_idle()
	assert fake(left).closed


def test_a_conversation_whose_account_hits_its_limits_goes_on_with_another(core: tuple[app_module.Core, Peer], tmp_path: Path) -> None:
	core_, peer = core
	conversation = core_.registry.current()
	first = core_.focused()
	core_.on_hook(conversation.id, event("StopFailure", session_id="s1", error="rate_limit"))
	second = core_.sessions[conversation.id]
	assert fake(first).closed
	assert second is not first
	assert second.account.name == "pro"
	assert conversation.account == "pro"
	assert fake(second).sent == [app_module.CONTINUE]
	assert to_face.AccountSwitched(account="pro") in peer.sent


class TerminalSession(FakeSession):
	terminal = True


def test_the_remote_control_mode_runs_a_session_per_conversation(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	core_.engine = TerminalSession  # type: ignore[assignment]
	first = core_.registry.current()
	core_.type("Range le projet.")
	assert core_.on_conversation("new", "la météo") == "New conversation: la météo."
	second = core_.registry.focused
	core_.type("Quel temps ?")
	assert list(core_.sessions) == [first.id, second]
	assert fake(core_.sessions[first.id]).sent == ["Range le projet."]
	assert fake(core_.sessions[second]).sent == ["Quel temps ?"]


def test_the_remote_control_mode_stays_on_its_account_at_its_limits(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	core_.engine = TerminalSession  # type: ignore[assignment]
	conversation = core_.registry.current()
	only = core_.focused()
	core_.on_hook(conversation.id, event("StopFailure", session_id="s1", error="rate_limit"))
	assert core_.sessions[conversation.id] is only
	assert not fake(only).closed
	assert conversation.account == "perso"
	assert to_face.AccountSwitched not in peer.kinds()


def offered(off: list[str]) -> to_core.Offer:
	""" What her face tells the core of the tools, with a matrix whose switches `off` are off. """
	groups = [
		to_core.OfferedGroup(
			id=group.id, title=group.title, theme=group.theme, servers=list(group.servers), vital=group.vital,
			tools=[action.name for action in held],
		) for group, held in actions.GROUPS
	]
	return to_core.Tools(tools={"main": [], "child": []}, phrases={}, matrix={"revision": 1, "off": off}, groups=groups)


def test_a_server_switched_off_is_denied_to_the_sessions_once_she_has_nothing_running(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	core_.servers = {"blender": ["look", "generate_video"], "bot": ["send"]}
	core_.take_tools(offered([]), live=True)
	assert session.DENIED == []
	assert to_face.RestartWanted not in peer.kinds()

	core_.take_tools(offered(["other/blender/generate_video", "other/bot"]), live=True)
	assert session.DENIED == ["mcp__blender__generate_video", "mcp__bot"]
	assert peer.kinds()[-1] is to_face.RestartWanted
	assert to_face.Servers(servers=core_.servers, denied=session.DENIED) in peer.sent

	core_.take_tools(offered(["other/blender/generate_video", "other/bot"]), live=True)
	assert peer.kinds()[-1] is to_face.Servers


def test_a_session_that_loads_a_new_server_makes_it_known_and_remembered(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	core_.take_tools(offered(["other/blender"]), live=True)
	tools = ("Bash", "mcp__blender__look", "mcp__blender__generate_video")
	started = stream.Started("s1", "claude-opus-5-5", (("blender", "connected"),), tools)
	core_.on_loaded(core_.focused(), started)  # type: ignore[arg-type]
	assert core_.servers["blender"] == ["generate_video", "look"]
	assert mcp_servers.remembered() == core_.servers
	assert session.DENIED == ["mcp__blender"]
	assert peer.kinds()[-2:] == [to_face.RestartWanted, to_face.Servers]

	denied = replace(started, tools=("Bash",))
	core_.on_loaded(core_.focused(), denied)  # type: ignore[arg-type]
	assert core_.servers["blender"] == ["generate_video", "look"]


def test_a_switch_set_from_the_hub_is_written_for_her_face_and_the_hub_gets_the_whole_matrix(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, _peer = core
	core_.servers = {"bot": ["send"]}
	core_.take_tools(offered([]), live=True)
	core_.set_switch("other/bot/send", on=False)
	assert matrix.load().off == frozenset({"other/bot/send"})
	core_.take_tools(offered(["other/bot/send"]), live=True)
	tree = core_.matrix_tree()
	assert tree["off"] == ["other/bot/send"]
	assert {"id": "bot", "title": "bot", "tools": ["send"]} in tree["themes"][-1]["items"]
	minecraft = next(theme for theme in tree["themes"] if theme["id"] == "minecraft")
	assert "minecraft_quit" in minecraft["items"][0]["tools"]
	assert all(theme["id"] != "session" for theme in tree["themes"])

