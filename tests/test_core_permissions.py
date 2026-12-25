""" The permission requests of her sessions, as her core asks them of her face and the hub and gives their answer back. """
# Imports
import sys
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest
from claude_hooks import event
from pc_core import Peer, Stub, fake, started_core
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

import clairechan.app.core as app_module
import clairechan.engines.codex_process as codex_module
from clairechan.app import spoken_conversations
from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.app.sessions import cut, session
from clairechan.claude_code import hooks, stream
from clairechan.conversations.accounts import Account
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import asked_of
from clairechan.link import to_core, to_face
from clairechan.voice.meeting import MEETING


# Functions
@pytest.fixture
def core(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[app_module.Core, Peer]:
	return started_core(tmp_path, monkeypatch)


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
	core_.reload.apply_when_free()
	assert face.applied == 0 and core_.reload.waiting

	core_.permissions.add(asking, "r1", "Write", {"file_path": "a.txt"})  # type: ignore[arg-type]
	core_.reload.apply_when_free()
	assert face.applied == 1 and not core_.reload.waiting

	spoken_conversations.answer(core_, "new", "la météo")
	other = fake(core_.focused())
	other.busy = True
	core_.reload.apply_when_free()
	assert face.applied == 1 and core_.reload.waiting


def test_a_change_of_code_waits_for_the_stop_hooks_of_a_turn_that_ended(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	face = core_.face
	assert isinstance(face, Stub)
	ended = fake(core_.focused())
	ended.hooks_running = True
	core_.reload.apply_when_free()
	assert face.applied == 0

	ended.hooks_running = False
	eventually(lambda: face.applied, "the change to be applied")


def test_a_change_of_code_waits_for_the_transcription_to_stop(
	core: tuple[app_module.Core, Peer], monkeypatch: pytest.MonkeyPatch,
) -> None:
	core_, _peer = core
	face = core_.face
	assert isinstance(face, Stub)
	running = threading.Event()
	running.set()
	monkeypatch.setattr(MEETING, "running", running)
	core_.reload.apply_when_free()
	assert face.applied == 0 and core_.reload.waiting

	running.clear()
	core_.reload.apply_when_free()
	assert face.applied == 1


def test_the_permission_requests_of_a_session_that_ends_leave_her_face(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	conversation = core_.registry.current()
	asking = core_.focused()
	core_.permissions.add(asking, "r1", "Write", {"file_path": "a.txt"})
	core_.on_hook(conversation.id, event("StopFailure", session_id="s1", error="rate_limit"))
	assert to_face.PermissionExpired(request=1) in peer.sent
	assert not core_.permissions.open

	living = core_.focused()
	living.started_at = -cut.SESSION_RETRY_S
	core_.permissions.add(living, "r2", "Write", {"file_path": "b.txt"})
	core_.cut.on_session_died(living)
	assert to_face.PermissionExpired(request=2) in peer.sent
	assert not core_.permissions.open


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

