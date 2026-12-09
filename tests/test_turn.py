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
			assistant.on_hook(event("Stop", last_assistant_message="Fini."))
		case "failure":
			assistant.on_hook(event("StopFailure", error="server_error"))
		case "stopped":
			notices.tell_stopped(assistant)
		case _:
			notices.tell_session_lost(assistant)


def test_she_asks_for_a_compaction_of_the_session_only_while_she_is_free(assistant: Assistant) -> None:
	idled: list[bool] = []
	assistant.idle.connect(lambda: idled.append(True))
	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	assistant.idle_timer.timeout.emit()
	assert idled == []

	assistant.on_hook(event("Stop", last_assistant_message="C'est rangé."))
	assistant.idle_timer.timeout.emit()
	assert idled == [True]


@pytest.mark.parametrize("how", ["stop", "failure", "stopped", "lost"])
def test_every_end_of_a_turn_sends_the_commands_that_waited_for_it(assistant: Assistant, how: str) -> None:
	sent = sent_by(assistant)
	assistant.on_hook(event("PreCompact", trigger="manual", custom_instructions=None))
	assistant.on_command("ouvre Spotify")
	assert sent == []

	end_the_turn(assistant, how)
	assert sent == ["ouvre Spotify"]


def test_the_long_turn_timer_runs_again_once_her_requests_are_settled(assistant: Assistant, core: list[to_core.ToCore]) -> None:
	assistant.on_hook(event("UserPromptSubmit", prompt="supprime le dossier build"))
	assert assistant.long_task.isActive()
	ask(assistant, "Bash", {"command": "rm -r build"})
	ask(assistant, "Bash", {"command": "rm -r dist"})
	assert not assistant.long_task.isActive()

	say_it(assistant)
	assistant.permissions.on_verdict(verdict=True)
	assert not assistant.long_task.isActive()

	say_it(assistant)
	assistant.permissions.on_verdict(verdict=True)
	assert assistant.long_task.isActive()
	assert len(verdicts(core)) == 2


def test_what_the_agents_write_stays_off_a_bubble_that_holds_her_reply_until_it_is_dismissed(assistant: Assistant) -> None:
	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	assistant.on_hook(event("SubagentStart", agent_id="a1"))
	assistant.on_hook(event("Stop", last_assistant_message="Je confie ça à l'expert."))
	assistant.on_hook(event("MessageDisplay", message_id="m1", delta="L'expert range.", final=True))
	assert assistant.avatar.bubble.text == "Je confie ça à l'expert."

	assistant.presence.dismiss.stop()
	assistant.on_hook(event("MessageDisplay", message_id="m2", delta="L'expert a fini.", final=True))
	assert assistant.avatar.bubble.text == "L'expert a fini."

