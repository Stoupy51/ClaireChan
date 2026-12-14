""" Her core, which routes the events of her conversations and switches their account, on sessions that play their part. """
# Imports
import sys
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
from waiting import eventually

import clairechan.app.core as app_module
import clairechan.app.permissions as permissions_module
import clairechan.engines.codex_process as codex_module
from clairechan import matrix
from clairechan.app import spoken_conversations
from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.app.sessions import session
from clairechan.claude_code import hooks, mcp_servers, stream
from clairechan.config import Config
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.registry import Conversation, Registry
from clairechan.face import actions
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import asked_of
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
	happened = Signal(object, object)
	stopped = Signal(object)
	stuck = Signal(object, str)
	terminal: bool = False

	def __init__(self, conversation: Conversation, account: Account, *_args: object) -> None:
		super().__init__()
		self.conversation, self.account = conversation, account
		self.choice = conversation.choice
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

	def answer(self, request: str, _tool_input: JsonDict, *, allowed: bool | None, answers: dict[str, str] | None = None) -> None:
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
		self.compactions: set[str] = set()

	def apply_changes(self) -> None:
		self.applied += 1

	def for_session(self, conversation: str) -> str:
		return self.urls["main"]

	def revoke(self, conversation: str) -> None:
		pass

	def offer(self, _tools: JsonDict) -> list[str]:
		""" Every session holds a stream, told its tools changed. """
		return []


# Functions
@pytest.fixture
def core(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[app_module.Core, Peer]:
	peer = Peer()
	for module in (app_module, app_module.desktop, permissions_module):
		monkeypatch.setattr(module, "PEER", peer)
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

	assert spoken_conversations.answer(core_, "new", "la météo") == "New conversation: la météo."
	assert peer.sent[-1] == to_face.Focus(busy=False)
	core_.on_hook(first.id, event("Stop", session_id="s1", last_assistant_message="Les tests passent."))
	assert peer.sent[-1] == to_face.Background(title=first.title, reply="Les tests passent.", failed=False)
	assert first.session == "s1"

	core_.on_hook(core_.registry.focused, event("UserPromptSubmit", session_id="s2", prompt="Quel temps ?"))
	assert peer.kinds()[-1] is to_face.Hook
	assert spoken_conversations.answer(core_, "switch", "le projet") == f"Back to {first.title}."
	assert core_.registry.current() is first


def test_a_model_picked_during_a_turn_starts_her_session_again_on_the_next_prompt(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	conversation = core_.registry.current()
	core_.type("Salut.")
	first = fake(core_.sessions[conversation.id])
	first.busy, first.taking = True, False
	conversation.model, conversation.effort = "haiku", "low"
	assert core_.session_of(conversation) is first

	first.busy = False
	core_.type("Encore.")
	second = fake(core_.sessions[conversation.id])
	assert second is not first
	assert first.closed
	assert (second.choice.model, second.choice.effort, second.sent) == ("haiku", "low", ["Encore."])


def test_a_new_conversation_starts_on_the_account_picked_on_the_hub_and_a_started_one_stays_on_its_own(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, _peer = core
	core_.pool = Pool([Account("perso"), Account("pro")])
	core_.pool.preferred = "pro"
	started = core_.registry.add("Le site")
	started.account, started.session = "perso", "s1"
	fresh = core_.registry.add("La météo")

	assert (core_.session_of(fresh).account.name, core_.session_of(started).account.name) == ("pro", "perso")


def test_a_piece_of_text_that_arrives_after_the_stop_of_its_turn_reaches_neither_her_face_nor_the_hub(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	told: list[str] = []

	def on_hook(_conversation: Conversation, hook: hooks.Event) -> bool:
		told.append(type(hook).__name__)
		return False

	core_.hub = SimpleNamespace(on_hook=on_hook, on_session=lambda _conversation: None)  # type: ignore[assignment]
	core_.listener.corrector = SimpleNamespace(remember=lambda *_arguments: None)  # type: ignore[attr-defined]
	focused = core_.registry.focused
	piece = event("MessageDisplay", message_id="m1", delta="Les tests passent.", final=True)
	core_.on_hook(focused, event("UserPromptSubmit", prompt="Lance les tests."))
	core_.on_hook(focused, piece)
	core_.on_hook(focused, event("Stop", last_assistant_message="Les tests passent."))
	core_.on_hook(focused, piece)
	assert told == ["UserPromptSubmit", "MessageDisplay", "Stop"]
	assert peer.kinds().count(to_face.Hook) == 3


def test_the_code_changed_is_reloaded_only_once_no_conversation_runs_a_turn(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	working = core_.registry.current()
	core_.type("Lance les tests.")
	spoken_conversations.answer(core_, "new", "la météo")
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
	spoken_conversations.answer(core_, "new", "")
	core_.permissions.add(asking, "r1", "Write", {"file_path": "a.txt"})
	asked = to_face.Permission(request=1, tool="Write", input={"file_path": "a.txt"}, title="New conversation")
	assert peer.sent[-1] == asked
	core_.permissions.answer(1, allowed=True)
	core_.permissions.answer(1, allowed=False)
	assert fake(asking).answers == [("r1", True)]
	core_.permissions.answer(7, allowed=True)
	assert fake(asking).answers == [("r1", True)]


def told_to_the_hub(core_: app_module.Core) -> list[str]:
	""" Has the hub stand in as a bridge that keeps what the core tells it of the requests: their events, in order. """
	told: list[str] = []

	def tell(_conversation: str, told_event: to_hub.Asked | to_hub.Expired) -> None:
		told.append(f"{type(told_event).__name__.lower()} {told_event.request}")

	core_.hub = SimpleNamespace(link=SimpleNamespace(tell=tell), release=lambda _conversation: None)  # type: ignore[assignment]
	core_.permissions.hub = core_.hub  # type: ignore[assignment]
	return told


def ask(core_: app_module.Core, asking: session.Session, request: str, tool: str, tool_input: JsonDict) -> None:
	""" Has a session ask the user's permission, as `Session.ask` tells it: whole for her face, shaped for the hub. """
	core_.on_happened(asking, stream.Asked(request, tool, tool_input))
	core_.on_happened(asking, asked_of(request, tool, tool_input))


def test_a_permission_her_voice_got_no_answer_to_stays_open_for_the_phone_on_a_pc_with_the_hub(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	told = told_to_the_hub(core_)
	asking = core_.focused()
	ask(core_, asking, "r1", "Bash", {"command": "git push"})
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
	ask(core_, asking, "r1", "Write", {"file_path": "a.txt"})
	core_.on_happened(asking, to_hub.Expired(request="r1"))
	assert peer.sent[-1] == to_face.PermissionExpired(request=1, open=terminal)
	assert told == ["asked r1", "expired r1"]
	assert not core_.permissions.open
	core_.permissions.answer(1, allowed=True)
	assert fake(asking).answers == []


def test_a_prompt_said_while_a_request_waits_is_sent_once_the_request_expired(
	core: tuple[app_module.Core, Peer], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core_, _peer = core

	def send(_message: to_hub.Frame) -> None:
		""" Stands in for the hub, which this test does not reach. """

	link = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path)
	monkeypatch.setattr(link, "send", send)
	core_.hub = core_.permissions.hub = HubBridge(link, core_)
	asking = core_.focused()
	fake(asking).busy = True
	core_.type("Et la couverture ?")
	assert fake(asking).sent == []
	core_.on_happened(asking, to_hub.Expired(request="r1"))
	assert fake(asking).sent == ["Et la couverture ?"]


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

	spoken_conversations.answer(core_, "new", "la météo")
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
	spoken_conversations.answer(core_, "new", "la météo")
	second = core_.focused()
	core_.on_message(to_core.Interrupt())
	assert (fake(first).stops, fake(second).stops) == (0, 1)


def test_a_conversation_left_aside_closes_after_a_while_without_a_turn(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	left = core_.focused()
	core_.pool.accounts.append(Account("plus", engine="codex"))
	app_module.desktop.start_sessions(core_)
	codex, = (s for s in core_.sessions.values() if s.account.engine == "codex")
	assert core_.focused() is left
	spoken_conversations.answer(core_, "new", "la météo")
	core_.close_idle()
	assert not fake(left).closed
	left.active_at = codex.active_at = time.monotonic() - app_module.IDLE_CLOSE_S - 1
	core_.close_idle()
	assert fake(left).closed and not fake(codex).closed


def test_a_conversation_whose_account_hits_its_limits_goes_on_with_another(core: tuple[app_module.Core, Peer], tmp_path: Path) -> None:
	core_, peer = core
	conversation = core_.registry.current()
	first = core_.focused()
	core_.on_happened(first, to_hub.Limits(used={}, allowed=False, account="perso"))
	core_.on_happened(first, to_hub.Failed(text="rate_limit"))
	second = core_.sessions[conversation.id]
	assert fake(first).closed
	assert second is not first
	assert second.account.name == "pro"
	assert conversation.account == "pro"
	assert fake(second).sent == ["Continue."]
	assert to_face.AccountSwitched(account="pro") in peer.sent


class TerminalSession(FakeSession):
	terminal = True


def test_the_remote_control_mode_runs_a_session_per_conversation(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	core_.engine = TerminalSession  # type: ignore[assignment]
	first = core_.registry.current()
	core_.type("Range le projet.")
	assert spoken_conversations.answer(core_, "new", "la météo") == "New conversation: la météo."
	second = core_.registry.focused
	core_.type("Quel temps ?")
	assert list(core_.sessions) == [first.id, second]
	assert fake(core_.sessions[first.id]).sent == ["Range le projet."]
	assert fake(core_.sessions[second]).sent == ["Quel temps ?"]


def test_a_session_is_told_whether_the_hub_listens_as_it_starts(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	assert not core_.focused().hub_listens
	core_.sessions.clear()
	core_.hub = SimpleNamespace(link=SimpleNamespace(relay=SimpleNamespace(servers={})))  # type: ignore[assignment]
	assert core_.focused().hub_listens


def test_the_remote_control_mode_stays_on_its_account_at_its_limits(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	core_.engine = TerminalSession  # type: ignore[assignment]
	conversation = core_.registry.current()
	only = core_.focused()
	core_.on_happened(only, to_hub.Limits(used={}, allowed=False, account="perso"))
	core_.on_happened(only, to_hub.Failed(text="rate_limit"))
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
	core_.switches.servers = {"blender": ["look", "generate_video"], "bot": ["send"]}
	core_.take_tools(offered([]), live=True)
	assert session.DENIED == []
	assert to_face.RestartWanted not in peer.kinds()

	core_.take_tools(offered(["other/blender/generate_video", "other/bot"]), live=True)
	assert session.DENIED == ["mcp__blender__generate_video", "mcp__bot"]
	assert peer.kinds()[-1] is to_face.RestartWanted
	assert to_face.Servers(servers=core_.switches.servers, denied=session.DENIED) in peer.sent

	core_.take_tools(offered(["other/blender/generate_video", "other/bot"]), live=True)
	assert peer.kinds()[-1] is to_face.Servers


def test_a_session_that_loads_a_new_server_makes_it_known_and_remembered(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	core_.take_tools(offered(["other/blender"]), live=True)
	tools = ("Bash", "mcp__blender__look", "mcp__blender__generate_video")
	started = stream.Started("s1", "claude-opus-5-5", (("blender", "connected"),), tools)
	core_.on_happened(core_.focused(), started)  # type: ignore[arg-type]
	assert core_.switches.servers["blender"] == ["generate_video", "look"]
	assert mcp_servers.remembered() == core_.switches.servers
	assert session.DENIED == ["mcp__blender"]
	assert peer.kinds()[-2:] == [to_face.RestartWanted, to_face.Servers]

	denied = replace(started, tools=("Bash",))
	core_.on_happened(core_.focused(), denied)  # type: ignore[arg-type]
	assert core_.switches.servers["blender"] == ["generate_video", "look"]


def test_a_switch_set_from_the_hub_is_written_for_her_face_and_the_hub_gets_the_whole_matrix(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, _peer = core
	core_.switches.servers = {"bot": ["send"]}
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


def test_a_codex_sister_reports_back_to_the_parent_in_the_same_folder(core: tuple[app_module.Core, Peer], tmp_path: Path) -> None:
	core_, _peer = core
	core_.pool.accounts.append(Account("plus", tmp_path, engine="codex"))
	parent = core_.focused()
	core_.listener.config = replace(core_.listener.config, agent_model="gpt-6.3-astra")
	task = core_.sisters.resolve({"name": "Review", "brief": "Check the change", "folder": str(tmp_path), "effort": "high"})
	assert task["engine"] == "codex"
	core_.sisters.launch_sister(parent.conversation.id, task)
	child = next(entry for entry in core_.registry.conversations if entry.parent)
	assert child.cwd == str(tmp_path.resolve()) and child.model == "gpt-6.3-astra"
	assert child.reviewer == "auto_review" and child.account == "plus"
	assert fake(core_.sessions[child.id]).sent == ["Check the change"]
	assert core_.registry.focused == parent.conversation.id
	core_.on_hook(child.id, event("Stop", last_assistant_message="Looks good"))
	assert fake(parent).sent[-1].endswith("Looks good")
	assert parent.account.engine == "claude"


def test_a_chatgpt_turn_drives_the_pc_hooks_and_permissions(
	core: tuple[app_module.Core, Peer], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_files: None,
) -> None:
	core_, peer = core
	core_.engine = app_module.StreamSession
	core_.pool.accounts.append(Account("plus", tmp_path, engine="codex"))
	core_.listener.corrector = SimpleNamespace(remember=lambda *_args: None)  # type: ignore[attr-defined]
	fake_codex = Path(__file__).with_name("fake_codex.py")
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, str(fake_codex), str(tmp_path / "log")))
	conversation = core_.registry.current()
	conversation.cwd, conversation.session = str(tmp_path), "claude-thread"
	core_.type("/model gpt-6.3-astra")
	assert not conversation.model and to_face.ConfirmModel in peer.kinds()
	core_.on_message(to_core.ConfirmModel(conversation=conversation.id, model="gpt-6.3-astra"))
	agent = core_.focused()
	try:
		eventually(agent.started.is_set, "Codex to open its thread before the first prompt")
		assert conversation.session == "th1" and conversation.account == "plus"
		agent.send("push")
		eventually(lambda: core_.permissions.open, "the permission request to reach the PC")
		assert agent.busy
		core_.permissions.answer(next(iter(core_.permissions.open)), allowed=False)
		eventually(lambda: not agent.occupied, "Codex's turn to end")
		assert to_face.Permission in peer.kinds()
		assert any(isinstance(frame, to_face.Hook) and isinstance(frame.event, hooks.Stop) for frame in peer.sent)
	finally:
		core_.drop(agent)

