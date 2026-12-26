""" When a turn runs, what holds the commands back and when they go: the states of her assistant between a prompt and a reply. """
# Imports
import pytest
from claude_hooks import event
from pc_app import ask, say_it, sent_by, verdicts

from clairechan.face import notices
from clairechan.face.assistant import Assistant
from clairechan.link import to_core


# Functions
def end_the_turn(assistant: Assistant, how: str) -> None:
	""" Ends the turn the way the session, her face or the user does. """
	match how:
		case "stop":
			assistant.turn.on_hook(event("Stop", last_assistant_message="Fini."))
		case "failure":
			assistant.turn.on_hook(event("StopFailure", error="server_error"))
		case "stopped":
			notices.tell_stopped(assistant)
		case _:
			notices.tell_session_lost(assistant)


def test_she_asks_for_a_compaction_of_the_session_only_while_she_is_free(assistant: Assistant) -> None:
	idled: list[bool] = []
	assistant.turn.idle.connect(lambda: idled.append(True))
	assistant.turn.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	assistant.turn.idle_timer.timeout.emit()
	assert idled == []

	assistant.turn.on_hook(event("Stop", last_assistant_message="C'est rangé."))
	assistant.turn.idle_timer.timeout.emit()
	assert idled == [True]


@pytest.mark.parametrize("how", ["stop", "failure", "stopped", "lost"])
def test_every_end_of_a_turn_sends_the_commands_that_waited_for_it(assistant: Assistant, how: str) -> None:
	sent = sent_by(assistant)
	assistant.turn.on_hook(event("PreCompact", trigger="manual", custom_instructions=None))
	assistant.on_command("ouvre Spotify")
	assert sent == []

	end_the_turn(assistant, how)
	assert sent == ["ouvre Spotify"]


def test_a_turn_that_ends_without_a_word_leaves_the_last_reply_up_for_a_moment(assistant: Assistant) -> None:
	assistant.turn.on_hook(event("Stop", last_assistant_message="C'est rangé."))
	assistant.turn.on_hook(event("UserPromptSubmit", prompt="<task-notification>Done</task-notification>"))
	assert not assistant.presence.showing

	assistant.turn.on_hook(event("Stop"))
	assert assistant.avatar.bubble.text == "C'est rangé."
	assert assistant.presence.showing and not assistant.turn.busy


def test_the_long_turn_timer_runs_again_once_her_requests_are_settled(assistant: Assistant, core: list[to_core.ToCore]) -> None:
	assistant.turn.on_hook(event("UserPromptSubmit", prompt="supprime le dossier build"))
	assert assistant.turn.long_task.isActive()
	ask(assistant, "Bash", {"command": "rm -r build"})
	ask(assistant, "Bash", {"command": "rm -r dist"})
	assert not assistant.turn.long_task.isActive()

	say_it(assistant)
	assistant.permissions.on_verdict(verdict=True)
	assert not assistant.turn.long_task.isActive()

	say_it(assistant)
	assistant.permissions.on_verdict(verdict=True)
	assert assistant.turn.long_task.isActive()
	assert len(verdicts(core)) == 2


def test_closing_her_goodbye_leaves_her_up_and_frees_nothing_while_the_app_quits(assistant: Assistant) -> None:
	freed: list[bool] = []
	restarts: list[bool] = []
	idled: list[bool] = []
	assistant.free.connect(lambda: freed.append(True))
	assistant.turn.restart.connect(lambda: restarts.append(True))
	assistant.turn.idle.connect(lambda: idled.append(True))
	assistant.turn.restart_pending = True
	notices.say_goodbye(assistant, 0)
	assistant.leave()
	assistant.turn.idle_timer.timeout.emit()
	assert not assistant.avatar.vanishing
	assert (freed, restarts, idled) == ([], [], [])


def test_switching_conversation_during_a_compaction_no_longer_holds_the_commands_back(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.turn.on_hook(event("PreCompact", trigger="manual", custom_instructions=None))
	assistant.turn.on_focus(busy=False)
	assistant.on_command("ouvre Spotify")
	assert sent == ["ouvre Spotify"]


def test_what_the_agents_write_stays_off_a_bubble_that_holds_her_reply_until_it_is_dismissed(assistant: Assistant) -> None:
	assistant.turn.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	assistant.turn.on_hook(event("SubagentStart", agent_id="a1"))
	assistant.turn.on_hook(event("Stop", last_assistant_message="Je confie ça à l'expert."))
	assistant.turn.on_hook(event("MessageDisplay", message_id="m1", delta="L'expert range.", final=True))
	assert assistant.avatar.bubble.text == "Je confie ça à l'expert."

	assistant.presence.dismiss.stop()
	assistant.turn.on_hook(event("MessageDisplay", message_id="m2", delta="L'expert a fini.", final=True))
	assert assistant.avatar.bubble.text == "L'expert a fini."

