""" Claire's reactions to the session's hook events, and the queue that keeps commands from being typed during a turn. """
# Imports
import webbrowser
from concurrent.futures import Future
from ctypes import windll
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict

import clairechan.app as app
import clairechan.config
from clairechan.actions.keys import VK_MUTE
from clairechan.actions.screen import copy_to_clipboard, read_clipboard
from clairechan.assistant import ANSWER_WINDOW_MS, FILLERS, SPEECH_WAIT_MS, Assistant, Verdict
from clairechan.config import DEFAULTS, Config
from clairechan.i18n import tr
from clairechan.overlay import avatar as avatar_module
from clairechan.overlay.avatar import Avatar, Pill


# Functions
@pytest.fixture
def assistant(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> Assistant:
	monkeypatch.setattr(avatar_module, "chime", mute)
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	return Assistant(Avatar(), Pill(), Config.load())


def mute(_cue: str) -> None:
	""" Stands in for the chimes, which would ring on the speakers during the tests. """


def hook(name: str, **fields: object) -> JsonDict:
	return {"hook_event_name": name, **fields}


def sent_by(assistant: Assistant) -> list[str]:
	""" The commands the assistant sends from now on. """
	sent: list[str] = []

	def keep(text: str, _origin: str) -> None:
		sent.append(text)

	assistant.send.connect(keep)
	return sent


def say_it(assistant: Assistant, seconds: float = 0.0) -> None:
	""" Her voice starts saying a line that lasts `seconds`, as it tells her face. """
	assistant.on_speaking(((0.0, "e"), (seconds, "")))


def test_she_names_the_surfaces_a_claude_code_update_broke(assistant: Assistant) -> None:
	assistant.on_claude_code_broke("2.1.400", {"usage": "no limits", "hooks": "PreCompact has no trigger"})
	assert assistant.avatar.bubble.text == "Claude Code updated to 2.1.400 and I can no longer read: usage, hooks. The log says why."


def test_a_command_joins_the_running_turn_but_waits_for_a_permission_she_asks(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_command("ouvre Spotify")
	assistant.on_hook(hook("UserPromptSubmit", prompt="ouvre Spotify"))
	assistant.on_command("mets de la musique")
	assert sent == ["ouvre Spotify", "mets de la musique"]

	assistant.on_permission_request("Bash", {"command": "rm -r build"}, "", Future())
	assistant.on_command("monte le son")
	assert sent == ["ouvre Spotify", "mets de la musique"]
	say_it(assistant)
	assistant.on_verdict(allowed=True)
	assert sent == ["ouvre Spotify", "mets de la musique", "monte le son"]


def test_a_child_sessions_report_is_sent_as_written_by_the_app_and_what_the_user_says_as_theirs(assistant: Assistant) -> None:
	sent: list[tuple[str, str]] = []

	def keep(text: str, origin: str) -> None:
		sent.append((text, origin))

	assistant.send.connect(keep)
	assistant.on_child_finished("tests", "c-1")
	assistant.on_hook(hook("UserPromptSubmit", prompt=sent[0][0]))
	assistant.on_command("ouvre Spotify")
	assert [origin for _text, origin in sent] == ["child", ""]
	assert "tests (c-1)" in sent[0][0]


def test_commands_wait_for_a_compaction_between_turns(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_hook(hook("PreCompact", trigger="manual", custom_instructions=None))
	assistant.on_command("ouvre Spotify")
	assert sent == []

	assistant.on_hook(hook("PostCompact", trigger="manual", compact_summary="Résumé"))
	assert sent == ["ouvre Spotify"]


def test_an_automatic_compaction_keeps_the_turn_running(assistant: Assistant) -> None:
	assistant.on_hook(hook("UserPromptSubmit", prompt="range le projet"))
	assistant.on_hook(hook("PreCompact", trigger="auto", custom_instructions=None))
	assistant.on_hook(hook("PostCompact", trigger="auto", compact_summary="Résumé"))
	assert assistant.busy


def test_a_request_that_starts_with_google_is_searched_in_the_browser_and_not_sent_to_the_session(
	assistant: Assistant, monkeypatch: pytest.MonkeyPatch,
) -> None:
	opened: list[str] = []
	monkeypatch.setattr(webbrowser, "open", opened.append)
	sent = sent_by(assistant)
	assistant.on_command("Google comment faire un item modifier en datapack.")
	assistant.on_command("Gogle, l'été & C# ?")
	assert opened == [
		"https://www.google.com/search?q=comment+faire+un+item+modifier+en+datapack",
		"https://www.google.com/search?q=l%27%C3%A9t%C3%A9+%26+C%23",
	]
	assert sent == []

	assistant.on_command("Google.")
	assistant.on_command("Ouvre Google Chrome.")
	assert sent == ["Google.", "Ouvre Google Chrome."]
	assert len(opened) == 2


def test_her_goodbye_stays_up_while_the_conversation_is_compacted_before_quitting(assistant: Assistant) -> None:
	assistant.on_quitting(180)
	assistant.on_hook(hook("PreCompact", trigger="manual", custom_instructions=None))
	assistant.on_hook(hook("PostCompact", trigger="manual", compact_summary="Résumé"))
	assert assistant.avatar.bubble.text == "Closing... I compact our conversation first, 3 min at most."
	assert not assistant.avatar.vanishing


def test_she_reads_and_fills_the_clipboard(assistant: Assistant) -> None:
	assert copy_to_clipboard("git push --force-with-lease") == "Copied, ready to paste."
	assert read_clipboard() == "git push --force-with-lease"


def log_nothing(session_transcript: str, agent_id: str) -> None:
	pass


def test_background_work_keeps_the_pill_until_its_result(assistant: Assistant, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr("clairechan.assistant.log_usage", log_nothing)
	assistant.on_hook(hook("UserPromptSubmit", prompt="range le projet"))
	assistant.on_hook(hook("SubagentStart", agent_id="a1", agent_type="expert"))
	assistant.on_hook(hook("Stop", last_assistant_message="Je confie ça à l'expert."))
	assistant.leave()
	assert assistant.pill.isVisible()

	assistant.on_hook(hook("SubagentStop", agent_id="a1", agent_type="expert", transcript_path="", last_assistant_message="Rangé."))
	assistant.on_hook(hook("UserPromptSubmit", prompt="L'expert a fini."))
	assistant.on_hook(hook("Stop", last_assistant_message="Le projet est rangé."))
	assert not assistant.pill.isVisible()
	assert assistant.avatar.bubble.text == "Le projet est rangé."


def test_she_says_one_filler_when_the_first_agent_starts(assistant: Assistant) -> None:
	said: list[str] = []
	def record(text: str, _style: int) -> None:
		said.append(text)
	assistant.speak.connect(record)
	assistant.on_hook(hook("SubagentStart", agent_id="a1"))
	assistant.on_hook(hook("SubagentStart", agent_id="a2"))
	assert len(said) == 1
	assert said[0] in [tr(*filler) for filler in FILLERS]


def test_permission_is_asked_then_thanked(assistant: Assistant) -> None:
	command = {"command": "rm -r build", "description": "Supprime build"}
	assistant.on_hook(hook("UserPromptSubmit", prompt="supprime le dossier build"))
	assistant.on_hook(hook("PreToolUse", tool_name="Bash", tool_input=command, tool_use_id="t1"))
	assistant.on_permission_request("Bash", command, "", Future())
	assistant.on_hook(hook("PreToolUse", tool_name="ToolSearch", tool_input={}, tool_use_id="t2"))
	assistant.on_hook(hook("PostToolUse", tool_name="ToolSearch", tool_input={}, tool_response={}, tool_use_id="t2"))
	assert assistant.avatar.expression == "please"

	assistant.on_hook(hook("PostToolUse", tool_name="Bash", tool_input=command, tool_response={}, tool_use_id="t1"))
	assert assistant.avatar.expression == "thanks"



def test_local_actions_skip_the_session(assistant: Assistant, monkeypatch: pytest.MonkeyPatch) -> None:
	keys: list[int] = []
	def press(key: int, _scan: int, flags: int, _extra: int) -> None:
		if not flags:
			keys.append(key)
	monkeypatch.setattr(windll.user32, "keybd_event", press)
	sent = sent_by(assistant)
	assistant.on_command("Coupe le son.")
	assert keys == [VK_MUTE]
	assert sent == []
	assert assistant.avatar.expression == "present"


def test_a_corrected_request_shows_a_mark_that_turns_into_what_whisper_heard_and_back(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_command("Demande à Kubernetes.", "Demande à Cubernetis.")
	assert sent == ["Demande à Kubernetes."]
	bubble = assistant.avatar.bubble
	shown = [(bubble.text, bubble.document.toHtml())]
	for _ in range(2):
		assistant.on_heard_mark()
		shown.append((bubble.text, bubble.document.toHtml()))
	assert [avatar_module.HEARD_LINK in markup for _, markup in shown] == [True, True, True]
	assert ["Demande à Cubernetis." in text for text, _ in shown] == [False, True, False]
	assert all("Demande à Kubernetes." in text for text, _ in shown)
	assert sent == ["Demande à Kubernetes."]

	assistant.on_command("Demande à Kubernetes.")
	assert avatar_module.HEARD_LINK not in bubble.document.toHtml()


def test_stopping_a_headless_turn_without_agents_interrupts_it_rather_than_restarting(assistant: Assistant) -> None:
	interrupts: list[bool] = []
	restarts: list[bool] = []
	assistant.interrupt.connect(lambda: interrupts.append(True))
	assistant.restart.connect(lambda: restarts.append(True))
	assistant.on_hook(hook("UserPromptSubmit", prompt="range le projet"))
	assistant.on_command("Stop.")
	assert interrupts == [True]
	assert restarts == []
	assert not assistant.busy

	assistant.terminal = True
	assistant.on_command("Stop.")
	assert restarts == [True]


def test_stopping_everything_restarts_the_session_and_forgets_the_work(assistant: Assistant) -> None:
	restarts: list[bool] = []
	assistant.restart.connect(lambda: restarts.append(True))
	assistant.on_hook(hook("UserPromptSubmit", prompt="range le projet"))
	assistant.on_hook(hook("SubagentStart", agent_id="worker"))
	assistant.on_command("Stop.")
	assert restarts == [True]
	assert not assistant.busy
	assert not assistant.agents
	assert assistant.avatar.expression == "present"


def test_she_moves_only_to_a_screen_the_pc_has(assistant: Assistant) -> None:
	assistant.on_command("Va sur l'écran 3.")
	assert assistant.avatar.bubble.text == "I only see 1 screen."


def test_telling_her_to_restart_asks_for_the_whole_app_to_start_again(assistant: Assistant) -> None:
	restarts: list[bool] = []
	assistant.restart_app.connect(lambda: restarts.append(True))
	assistant.on_command("Relance-toi.")
	assert restarts == [True]
	assert assistant.avatar.expression == "present"


def test_switching_model_by_voice_types_it_into_the_session(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_command("Passe en Opus.")
	assert sent == ["/model opus"]


def test_a_spoken_verdict_answers_the_pending_permission_request(assistant: Assistant) -> None:
	answer: Future[Verdict] = Future()
	asking: list[bool | str] = []
	assistant.listening_for_answer.connect(asking.append)
	assistant.answer_settled.connect(lambda: asking.append("settled"))
	assistant.on_permission_request("Bash", {"command": "git status"}, "", answer)
	say_it(assistant)
	assistant.on_verdict(allowed=True)
	assert answer.result() is True
	assert asking == [False, "settled"]
	assert assistant.avatar.expression == "thanks"


def test_claudes_questions_are_answered_by_voice_one_after_the_other(assistant: Assistant) -> None:
	answer: Future[Verdict] = Future()
	asking: list[bool] = []
	assistant.listening_for_answer.connect(asking.append)
	color = {"header": "Color", "question": "Which color?", "options": [{"label": "Red"}, {"label": "Blue"}]}
	checks = {"question": "Which checks?", "multiSelect": True, "options": [{"label": "Tests"}, {"label": "Lint"}]}
	name = {"question": "Which name?", "options": [{"label": "claire"}, {"label": "chan"}]}
	assistant.on_permission_request("AskUserQuestion", {"questions": [color, checks, name]}, "", answer)
	assert asking == [True]
	shown = 'Color (1/3): Which color?\n○ Red\n○ Blue\n○ Other: say "other", then your answer\nChat about this: say "no"'
	assert assistant.avatar.bubble.text == shown
	assert not any(line[:1].isdigit() for line in str(assistant.avatar.bubble.source).splitlines())

	say_it(assistant)
	assistant.on_reply("Je ne sais pas.")
	assistant.on_reply("La deuxième.")
	assert "(2/3)" in assistant.avatar.bubble.text
	say_it(assistant)
	assistant.on_reply("Les tests et le lint.")
	say_it(assistant)
	assistant.on_reply("La trois.")
	say_it(assistant)
	assistant.on_reply("Non, plutôt Claire Chan.")
	assert answer.result() == {"Which color?": "Blue", "Which checks?": "Tests, Lint", "Which name?": "Non, plutôt Claire Chan."}
	assert not assistant.asking


@pytest.mark.parametrize("said", ["Non.", "On en discute.", "La quatre."])
def test_saying_no_to_claudes_questions_refuses_them_to_talk_them_over(assistant: Assistant, said: str) -> None:
	answer: Future[Verdict] = Future()
	question = {"question": "Which color?", "options": [{"label": "Red"}, {"label": "Blue"}]}
	assistant.on_permission_request("AskUserQuestion", {"questions": [question]}, "", answer)
	say_it(assistant)
	assistant.on_reply(said)
	assert answer.result() is False
	assert assistant.avatar.bubble.text == "All right, let's talk it over."


def test_a_permission_request_of_another_conversation_waits_for_the_one_she_asks(assistant: Assistant) -> None:
	first: Future[Verdict] = Future()
	second: Future[Verdict] = Future()
	assistant.on_permission_request("Bash", {"command": "git push"}, "", first)
	assistant.on_permission_request("Write", {"file_path": "notes.md"}, "Les notes", second)
	say_it(assistant)
	assistant.on_verdict(allowed=False)
	assert first.result() is False
	assert not second.done()
	assert assistant.asking
	assert "in Les notes" in assistant.avatar.bubble.text

	say_it(assistant)
	assistant.on_verdict(allowed=True)
	assert second.result() is True


def test_a_permission_answered_on_the_phone_is_no_longer_asked(assistant: Assistant) -> None:
	first: Future[Verdict] = Future()
	second: Future[Verdict] = Future()
	assistant.on_permission_request("Bash", {"command": "git push"}, "", first)
	assistant.on_permission_request("Write", {"file_path": "notes.md"}, "Les notes", second)
	assistant.on_answered_elsewhere(second)
	assert second.cancelled()
	assert not assistant.waiting
	assistant.on_answered_elsewhere(first)
	assert first.cancelled()
	assert not assistant.asking
	assert assistant.avatar.bubble.text == "Answered from your phone."


def test_a_second_yes_does_not_answer_the_next_request_before_she_has_said_it(assistant: Assistant) -> None:
	first: Future[Verdict] = Future()
	second: Future[Verdict] = Future()
	assistant.on_permission_request("Bash", {"command": "git status"}, "", first)
	assistant.on_permission_request("Bash", {"command": "git push --force"}, "Les tests", second)
	assistant.on_verdict(allowed=True)
	assert not first.done()

	say_it(assistant)
	assistant.on_verdict(allowed=True)
	assistant.on_verdict(allowed=True)
	assert first.result() is True
	assert not second.done()
	assert assistant.answer_window.remainingTime() > SPEECH_WAIT_MS

	say_it(assistant, 3.0)
	assert assistant.answer_window.interval() == 3000 + ANSWER_WINDOW_MS
	assistant.on_verdict(allowed=True)
	assert not second.done()
	assistant.answer_from = 0.0
	assistant.on_verdict(allowed=True)
	assert second.result() is True


def test_a_permission_request_nobody_answers_in_time_is_refused(assistant: Assistant) -> None:
	answer: Future[Verdict] = Future()
	assistant.config = replace(assistant.config, voice=False)
	assistant.on_permission_request("Bash", {"command": "git push"}, "", answer)
	assert assistant.answer_window.interval() == ANSWER_WINDOW_MS
	assistant.answer_window.timeout.emit()
	assert answer.cancelled()
	assert not assistant.asking
	assert assistant.avatar.bubble.text == "No answer, so I refused it."


def test_a_permission_request_unanswered_by_voice_waits_for_the_phone_on_a_runner_of_the_hub(assistant: Assistant) -> None:
	answer: Future[Verdict] = Future()
	assistant.phone = True
	assistant.config = replace(assistant.config, voice=False)
	assistant.on_permission_request("Bash", {"command": "git push"}, "", answer)
	assistant.answer_window.timeout.emit()
	assert answer.cancelled()
	assert not assistant.asking
	assert assistant.avatar.bubble.text == "No answer here: it waits for your phone."


def test_the_remote_control_mode_takes_the_answer_at_once_and_lets_its_hook_time_it(assistant: Assistant) -> None:
	answer: Future[Verdict] = Future()
	assistant.terminal = True
	assistant.on_permission_request("Bash", {"command": "git push"}, "", answer)
	assert not assistant.answer_window.isActive()
	assistant.on_verdict(allowed=True)
	assert answer.result() is True


def test_she_tells_when_another_conversation_ends_its_turn_but_not_while_she_asks(assistant: Assistant) -> None:
	assistant.on_background("Les tests", "Ils passent tous.", failed=False)
	assert assistant.avatar.bubble.text == "Les tests\nIls passent tous."
	assert assistant.avatar.expression == "present"

	assistant.on_permission_request("Bash", {"command": "git push"}, "", Future())
	assistant.on_background("La météo", "Il pleut.", failed=False)
	assert "Il pleut" not in assistant.avatar.bubble.text


def test_switching_conversation_drops_what_waited_for_the_last_one(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_hook(hook("UserPromptSubmit", prompt="range le projet"))
	assistant.on_permission_request("Bash", {"command": "rm -r build"}, "", Future())
	assistant.on_command("ouvre Spotify")
	assistant.on_focus(busy=False)
	assert not assistant.busy
	assistant.on_verdict(allowed=True)
	assert sent == []


def test_settings_of_a_new_app_restart_it_once_she_is_free(assistant: Assistant, monkeypatch: pytest.MonkeyPatch) -> None:
	restarts: list[bool] = []
	assistant.restart.connect(lambda: restarts.append(True))
	config = Config.load()
	assistant.on_config(config, ["wake"])
	assistant.leave()
	assert restarts == []

	assistant.on_hook(hook("UserPromptSubmit", prompt="range le projet"))
	assistant.on_config(config, ["prompt"])
	assistant.leave()
	assert restarts == []

	assistant.on_hook(hook("Stop", last_assistant_message="C'est rangé."))
	assistant.leave()
	assert restarts == [True]


def test_a_setting_changed_from_her_menu_is_applied_without_her_telling_it_unless_the_session_restarts(
	assistant: Assistant,
) -> None:
	config = Config.load()
	assistant.quiet |= {"wake_gate", "agent_model"}
	assistant.on_config(config, ["wake_gate"])
	assert assistant.avatar.bubble.text == "" and assistant.quiet == {"agent_model"}

	assistant.on_config(config, ["agent_model"])
	assert assistant.avatar.bubble.text.startswith("I'll restart the Claude session")
	assistant.on_config(config, ["wake"])
	assert assistant.avatar.bubble.text.startswith("I reread your config: wake.")


def test_she_stays_until_her_voice_has_said_her_reply_but_never_leaves_for_it(assistant: Assistant) -> None:
	said: list[str] = []

	def speak(text: str, _style: int) -> None:
		said.append(text)

	assistant.speak.connect(speak)
	assistant.on_hook(hook("Stop", last_assistant_message="The tests pass."))
	assistant.on_speaking(((0.0, "e"), (30.0, "")))
	assert said == ["The tests pass."]
	assert assistant.dismiss.remainingTime() > 30_000

	assistant.on_hook(hook("UserPromptSubmit", prompt="delete the build folder"))
	assistant.on_permission_request("Bash", {"command": "rm -r build", "description": "Delete it"}, "", Future())
	assistant.on_speaking(((0.0, "e"), (5.0, "")))
	assert not assistant.dismiss.isActive()


def test_previous_crash_is_logged_once_with_its_stack(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	crash_file = tmp_path / "crash.log"
	crash = "Windows fatal exception: access violation\n"
	crash_file.write_text(f"=== start 10:00 ===\n{crash}=== start 11:00 ===\n{crash}  File windows.py, line 50\n", encoding="utf-8")
	monkeypatch.setattr(app, "CRASH_FILE", crash_file)
	app.report_previous_crash()
	assert "line 50" in caplog.text
	assert caplog.text.count("access violation") == 1
	caplog.clear()
	crash_file.write_text(f"{crash_file.read_text(encoding='utf-8')}=== start 12:00 ===\n", encoding="utf-8")
	app.report_previous_crash()
	assert not caplog.text


def test_a_permission_request_refused_for_lack_of_an_answer_is_no_longer_asked(assistant: Assistant) -> None:
	first: Future[Verdict] = Future()
	second: Future[Verdict] = Future()
	third: Future[Verdict] = Future()
	settled: list[bool] = []
	assistant.answer_settled.connect(lambda: settled.append(True))
	assistant.on_permission_request("Bash", {"command": "git push"}, "", first)
	assistant.on_permission_request("Write", {"file_path": "notes.md"}, "Les notes", second)
	assistant.on_permission_request("Read", {"file_path": "a.md"}, "", third)
	assistant.on_permission_expired(second, left_open=False)
	assert second.cancelled()
	assistant.on_permission_expired(first, left_open=False)
	assert first.cancelled()
	assert settled == [True]
	assert assistant.asking
	say_it(assistant)
	assistant.on_verdict(allowed=True)
	assert third.result() is True


def test_a_request_left_open_in_the_dialog_holds_the_commands_until_it_is_answered(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.terminal = True
	answer: Future[Verdict] = Future()
	assistant.on_permission_request("Bash", {"command": "git push"}, "", answer)
	assistant.on_permission_expired(answer, left_open=True)
	assert not assistant.asking
	assistant.on_command("monte le son")
	assert sent == []
	assistant.on_hook(hook("PostToolUse", tool_name="Bash", tool_input={"command": "git push"}, tool_response={}))
	assert sent == ["monte le son"]


def test_a_dictation_never_brings_her_and_sends_her_away_when_ctrl_joins_the_keys_late(assistant: Assistant) -> None:
	assistant.on_typing()
	assert not assistant.avatar.isVisible()

	assistant.on_hold()
	assistant.on_typing()
	assert not assistant.listening and assistant.avatar.vanishing


def test_commands_typed_into_a_terminal_wait_for_the_question_it_shows(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_hook(hook("UserPromptSubmit", prompt="prépare un plan"))
	question = {"questions": [{"question": "Quel dossier ?"}]}
	assistant.on_hook(hook("PreToolUse", tool_name="AskUserQuestion", tool_input=question))
	assistant.on_command("mets de la musique")
	assert sent == ["mets de la musique"]

	assistant.terminal = True
	assistant.on_hook(hook("PreToolUse", tool_name="ExitPlanMode", tool_input={}))
	assistant.on_command("monte le son")
	assert sent == ["mets de la musique"]
	assistant.on_hook(hook("PostToolUse", tool_name="ExitPlanMode", tool_input={}, tool_response={}))
	assert sent == ["mets de la musique", "monte le son"]
def test_a_config_that_cannot_be_read_is_answered_when_a_meeting_starts(monkeypatch: pytest.MonkeyPatch) -> None:
	def broken() -> Config:
		raise ValueError("Invalid value (at line 3, column 9)")

	monkeypatch.setattr(app.Config, "load", broken)
	assert "ValueError" in app.start_meeting()
	assert not app.MEETING.running.is_set()


def test_a_table_stays_a_table_once_her_voice_starts_saying_it(assistant: Assistant) -> None:
	assistant.on_stop("| Chiffre | Lettre |\n|---|---|\n| 1 | A |")
	assistant.avatar.speak(((0.0, "a"), (0.5, "")))
	assert assistant.avatar.bubble.text.strip() == "Chiffre\tLettre\n1\tA"



def test_while_the_push_to_talk_keys_are_held_she_stays_whatever_the_session_does(assistant: Assistant) -> None:
	freed: list[bool] = []
	assistant.free.connect(lambda: freed.append(True))
	assistant.on_hook(hook("UserPromptSubmit", prompt="range le projet"))
	assistant.on_hold()
	assistant.on_hook(hook("Stop", last_assistant_message="Le projet est rangé."))
	assistant.on_hook(hook("UserPromptSubmit", prompt="Une autre session a fini."))
	assistant.long_task.timeout.emit()
	assistant.dismiss.timeout.emit()
	assert not assistant.pill.isVisible() and freed == []

	assistant.on_release()
	assert assistant.avatar.bubble.text == "One moment..."
	assistant.dismiss.timeout.emit()
	assert assistant.pill.isVisible()

