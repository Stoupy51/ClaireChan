""" Which conversations left aside her core closes, and which it starts again with the app. """
# Imports
import time
from pathlib import Path

import pytest
from claude_hooks import event
from pc_core import fake, started_core
from PySide6.QtWidgets import QApplication

from clairechan.app import spoken_conversations
from clairechan.app.sessions import desktop
from clairechan.conversations.accounts import Account

# Constants
CRON: dict[str, object] = {"id": "a08c4ad7", "schedule": "7 3 25 12 *", "recurring": False, "prompt": "Go on."}
TASK: dict[str, object] = {"id": "b1", "type": "shell", "status": "running", "description": "Film the map"}


# Functions
def test_a_conversation_left_aside_closes_after_a_while_without_a_turn(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	left = core.focused()
	core.pool.accounts.append(Account("plus", engine="codex"))
	desktop.start_sessions(core)
	codex, = (s for s in core.sessions.values() if s.account.engine == "codex")
	assert core.focused() is left

	spoken_conversations.answer(core, "new", "la météo")
	desktop.close_idle(core)
	assert not fake(left).closed

	left.active_at = codex.active_at = time.monotonic() - desktop.IDLE_CLOSE_S - 1
	desktop.close_idle(core)
	assert fake(left).closed and not fake(codex).closed


@pytest.mark.parametrize("expected", [{"session_crons": [CRON]}, {"background_tasks": [TASK]}])
def test_a_conversation_that_expects_a_scheduled_prompt_or_a_command_stays_open_until_it_expects_nothing(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expected: dict[str, object],
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	left = core.focused()
	spoken_conversations.answer(core, "new", "la météo")
	core.on_hook(left.conversation.id, event("Stop", last_assistant_message="I go on at 3:07.", **expected))
	left.active_at = time.monotonic() - desktop.IDLE_CLOSE_S - 1
	desktop.close_idle(core)
	assert not fake(left).closed

	core.on_hook(left.conversation.id, event("Stop", last_assistant_message="Done.", background_tasks=[], session_crons=[]))
	desktop.close_idle(core)
	assert fake(left).closed


@pytest.mark.parametrize(("expected", "started"), [({"session_crons": [CRON]}, True), ({"background_tasks": [TASK]}, False)])
def test_the_app_starts_again_the_conversations_that_scheduled_a_prompt(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, expected: dict[str, object], *, started: bool,
) -> None:
	core, _peer = started_core(tmp_path, monkeypatch)
	left = core.focused().conversation.id
	spoken_conversations.answer(core, "new", "la météo")
	core.on_hook(left, event("Stop", last_assistant_message="I go on at 3:07.", **expected))

	again, _peer = started_core(tmp_path, monkeypatch)
	assert again.registry.focused != left
	assert (left in again.sessions) == started

