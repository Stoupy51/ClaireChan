""" The prompts of a turn that a restart, a crash or an account at its limits cut, which its conversation is told again. """
# Imports
from pathlib import Path
from types import SimpleNamespace

import pytest
from claude_hooks import event
from hub_clients import decoded
from pc_core import fake, started_core
from PySide6.QtWidgets import QApplication

import clairechan.app.core as app_module
from clairechan.app import quitting, spoken_conversations
from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.app.sessions import cut
from clairechan.conversations.accounts import Account
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.handoff import told_again
from clairechan.link import to_core

# Constants
HELLO: to_core.Hello = to_core.Hello(tools={}, phrases={}, matrix={}, groups=[])


# Functions
def restarted(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> app_module.Core:
	""" Her core started on the conversations the one before left, once its face said hello. """
	core, _peer = started_core(tmp_path, monkeypatch)
	core.face = SimpleNamespace(on_hello=lambda: None)  # type: ignore[assignment]
	core.on_message(HELLO)
	QApplication.processEvents()
	return core


@pytest.fixture
def core(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> app_module.Core:
	return started_core(tmp_path, monkeypatch)[0]


@pytest.fixture
def paired(core: app_module.Core, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[app_module.Core, list[to_hub.Frame]]:
	link, told = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), list[to_hub.Frame]()
	monkeypatch.setattr(link, "send", told.append)
	core.hub = HubBridge(link, core)
	return core, told


def test_a_restart_of_the_app_tells_again_what_the_turn_it_cut_had_not_answered(
	core: app_module.Core, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	conversation = core.registry.focused
	core.type("Range le projet.")
	core.on_hook(conversation, event("UserPromptSubmit", prompt="Range le projet."))
	# Said on claude.ai, a prompt reaches the app by its hook alone
	core.on_hook(conversation, event("UserPromptSubmit", prompt="Et les tests ?"))

	again = restarted(tmp_path, monkeypatch)
	assert fake(again.sessions[conversation]).sent == [told_again(["Range le projet.", "Et les tests ?"])]
	# Cut again before its hook came, nothing is lost nor told twice
	again = restarted(tmp_path, monkeypatch)
	assert fake(again.sessions[conversation]).sent == [told_again(["Range le projet.", "Et les tests ?"])]


def test_a_turn_that_ended_or_was_stopped_is_not_told_again(
	core: app_module.Core, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	answered = core.focused()
	core.type("Range le projet.")
	core.on_hook(answered.conversation.id, event("UserPromptSubmit", prompt="Range le projet."))
	core.on_hook(answered.conversation.id, event("Stop", last_assistant_message="Rangé."))
	spoken_conversations.answer(core, "new", "la météo")
	core.type("Quel temps ?")
	core.on_stopped(core.focused())

	again = restarted(tmp_path, monkeypatch)
	assert [fake(session).sent for session in again.sessions.values()] == [[]]


def test_a_turn_that_failed_on_no_limit_is_not_told_again(
	core: app_module.Core, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core.type("Range le projet.")
	core.on_happened(core.focused(), to_hub.Failed(text="overloaded_error"))
	assert fake(restarted(tmp_path, monkeypatch).focused()).sent == []


def test_a_user_who_quits_drops_the_running_turn(
	core: app_module.Core, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(quitting, "shut_down", lambda _core: None)  # pyright: ignore[reportUnknownLambdaType, reportUnknownArgumentType]
	core.type("Range le projet.")
	core.on_message(to_core.Quit())
	assert fake(restarted(tmp_path, monkeypatch).focused()).sent == []


def test_a_claude_code_that_died_is_told_again_once_what_it_had_not_answered(core: app_module.Core) -> None:
	left = core.focused()
	core.type("Range le projet.")
	spoken_conversations.answer(core, "new", "la météo")
	for sent in ([told_again(["Range le projet."])], None):
		dying = core.sessions[left.conversation.id]
		dying.started_at = -cut.SESSION_RETRY_S
		core.on_happened(dying, to_hub.Died())
		QApplication.processEvents()
		live = core.sessions.get(left.conversation.id)
		assert (fake(live).sent if live else None) == sent


def test_her_face_starting_again_on_other_rules_has_the_turn_it_cuts_told_again(core: app_module.Core) -> None:
	core.face = SimpleNamespace(on_hello=lambda: None)  # type: ignore[assignment]
	core.tools.offer = lambda _tools: ["main"]  # type: ignore[method-assign]
	core.type("Range le projet.")
	core.on_message(HELLO)
	QApplication.processEvents()
	assert fake(core.focused()).sent == ["Range le projet.", told_again(["Range le projet."])]

	# Told to stop everything, she drops it
	core.on_hook(core.registry.focused, event("UserPromptSubmit", prompt=told_again(["Range le projet."])))
	core.on_message(to_core.RestartSession())
	QApplication.processEvents()
	assert len(fake(core.focused()).sent) == 2


def test_a_prompt_said_during_a_turn_survives_a_restart_unless_the_phone_cancelled_it(
	paired: tuple[app_module.Core, list[to_hub.Frame]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, _told = paired
	conversation = core.registry.current()
	core.on_hook(conversation.id, event("UserPromptSubmit", prompt="Range le projet."))
	core.type("Oublie.")
	core.type("Et la couverture ?")
	assert core.hub
	core.hub.on_message(decoded({"kind": "unqueue", "conversation": conversation.id, "key": 1}))
	assert fake(restarted(tmp_path, monkeypatch).focused()).sent == [told_again(["Range le projet.", "Et la couverture ?"])]


def test_the_hub_shows_what_the_app_tells_again_as_the_apps(
	paired: tuple[app_module.Core, list[to_hub.Frame]],
) -> None:
	core, told = paired
	assert core.hub
	core.hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "Range le projet."}))
	core.on_happened(core.sessions["phone-1"], to_hub.Failed(text="rate_limit", retry_at=2_000_000_000))
	QApplication.processEvents()
	text = told_again(["Range le projet."])
	assert fake(core.sessions["phone-1"]).sent == [text]
	core.on_hook("phone-1", event("UserPromptSubmit", prompt=text))
	assert to_hub.Event(conversation="phone-1", event=to_hub.Prompt(text=text, origin="app")) in told


def test_a_cut_turn_the_server_took_over_is_left_to_it(
	paired: tuple[app_module.Core, list[to_hub.Frame]],
) -> None:
	core, _told = paired
	conversation = core.registry.current()
	conversation.unanswered = ["Range le projet."]
	core.cut.mark(conversation)
	assert core.hub
	core.hub.on_message(decoded({"kind": "conversation", "id": conversation.id, "title": "Le site", "runner": "server"}))
	core.cut.tell_again()
	QApplication.processEvents()
	assert fake(core.focused()).sent == [] and conversation.unanswered == []


def test_a_codex_sister_cut_by_a_restart_goes_on_and_reports_to_its_parent(
	core: app_module.Core, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core.pool.accounts.append(Account("plus", tmp_path, engine="codex"))
	parent = core.registry.focused
	core.sisters.launch_sister(parent, {"name": "Review", "brief": "Check the change", "folder": str(tmp_path)})
	child = next(entry.id for entry in core.registry.conversations if entry.parent)
	core.on_hook(child, event("UserPromptSubmit", prompt="Check the change"))

	again, _peer = started_core(tmp_path, monkeypatch)
	again.pool.accounts.append(Account("plus", tmp_path, engine="codex"))
	again.cut.tell_again()
	QApplication.processEvents()
	assert fake(again.sessions[child]).sent == [told_again(["Check the change"])]
	again.on_hook(child, event("Stop", last_assistant_message="Looks good"))
	assert fake(again.sessions[parent]).sent[-1].endswith("Looks good")

