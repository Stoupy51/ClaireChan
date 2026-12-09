""" Claire's reactions to the session's hook events, and the queue that keeps commands from being typed during a turn. """
# Imports
import gc
import itertools
import weakref
import webbrowser
from ctypes import windll
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from claude_hooks import event
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict

import clairechan.config
from clairechan.config import DEFAULTS, Config
from clairechan.face import avatar as avatar_module
from clairechan.face.actions.keys import VK_MUTE
from clairechan.face.assistant import FILLERS, Assistant
from clairechan.face.avatar import pill
from clairechan.face.permission import asker as asker_module
from clairechan.face.permission.asker import SPEECH_WAIT_MS
from clairechan.i18n import tr
from clairechan.link import to_core, to_face

# Constants
NUMBERS = itertools.count(1)
""" The numbers the core gives the requests: never twice. """


# Functions
@pytest.fixture
def core(monkeypatch: pytest.MonkeyPatch) -> list[to_core.ToCore]:
	""" What her face tells the core while she asks permission requests. """
	told: list[to_core.ToCore] = []
	monkeypatch.setattr(asker_module, "PEER", SimpleNamespace(send=told.append))
	return told


def ask(assistant: Assistant, tool: str, tool_input: JsonDict, title: str = "", *, open_: bool = False) -> int:
	""" The core gives her a permission request, which she asks, or shows as open when `open_`: its number. """
	number = next(NUMBERS)
	assistant.permissions.on_request(to_face.Permission(request=number, tool=tool, input=tool_input, title=title, open=open_))
	return number


def verdicts(core: list[to_core.ToCore]) -> list[tuple[int, bool | None]]:
	""" The verdicts her face told the core, as their request and answer. """
	return [(message.request, message.allowed) for message in core if isinstance(message, to_core.Verdict)]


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
	text = assistant.avatar.bubble.text
	assert "2.1.400" in text and "usage, hooks" in text


def test_a_command_joins_the_running_turn_but_waits_for_a_permission_she_asks(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_command("ouvre Spotify")
	assistant.on_hook(event("UserPromptSubmit", prompt="ouvre Spotify"))
	assistant.on_command("mets de la musique")
	assert sent == ["ouvre Spotify", "mets de la musique"]

	ask(assistant, "Bash", {"command": "rm -r build"})
	assistant.on_command("monte le son")
	assert sent == ["ouvre Spotify", "mets de la musique"]
	say_it(assistant)
	assistant.permissions.on_verdict(verdict=True)
	assert sent == ["ouvre Spotify", "mets de la musique", "monte le son"]


def test_a_child_sessions_report_is_sent_as_written_by_the_app_and_what_the_user_says_as_theirs(assistant: Assistant) -> None:
	sent: list[tuple[str, str]] = []

	def keep(text: str, origin: str) -> None:
		sent.append((text, origin))

	assistant.send.connect(keep)
	assistant.on_child_finished("tests", "c-1")
	assistant.on_hook(event("UserPromptSubmit", prompt=sent[0][0]))
	assistant.on_command("ouvre Spotify")
	assert [origin for _text, origin in sent] == ["child", ""]
	assert "tests (c-1)" in sent[0][0]


def test_commands_wait_for_a_compaction_between_turns(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_hook(event("PreCompact", trigger="manual", custom_instructions=None))
	assistant.on_command("ouvre Spotify")
	assert sent == []

	assistant.on_hook(event("PostCompact", trigger="manual", compact_summary="Résumé"))
	assert sent == ["ouvre Spotify"]


def test_an_automatic_compaction_keeps_the_turn_running(assistant: Assistant) -> None:
	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	assistant.on_hook(event("PreCompact", trigger="auto", custom_instructions=None))
	assistant.on_hook(event("PostCompact", trigger="auto", compact_summary="Résumé"))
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
	assistant.on_hook(event("PreCompact", trigger="manual", custom_instructions=None))
	assistant.on_hook(event("PostCompact", trigger="manual", compact_summary="Résumé"))
	assert assistant.avatar.bubble.text == "Closing... I compact our conversation first, 3 min at most."
	assert not assistant.avatar.vanishing


def test_background_work_keeps_the_pill_until_its_result(assistant: Assistant, tmp_path: Path) -> None:
	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	assistant.on_hook(event("SubagentStart", agent_id="a1", agent_type="expert"))
	assistant.on_hook(event("Stop", last_assistant_message="Je confie ça à l'expert."))
	assistant.leave()
	assert assistant.pill.isVisible()

	transcript = str(tmp_path / "s1.jsonl")
	stopped = event("SubagentStop", agent_id="a1", agent_type="expert", transcript_path=transcript, last_assistant_message="Rangé.")
	assistant.on_hook(stopped)
	assistant.on_hook(event("UserPromptSubmit", prompt="L'expert a fini."))
	assistant.on_hook(event("Stop", last_assistant_message="Le projet est rangé."))
	assert not assistant.pill.isVisible()
	assert assistant.avatar.bubble.text == "Le projet est rangé."


def test_she_says_one_filler_when_the_first_agent_starts(assistant: Assistant) -> None:
	said: list[str] = []
	def record(text: str, _style: int) -> None:
		said.append(text)
	assistant.speak.connect(record)
	assistant.on_hook(event("SubagentStart", agent_id="a1"))
	assistant.on_hook(event("SubagentStart", agent_id="a2"))
	assert len(said) == 1
	assert said[0] in [tr(*filler) for filler in FILLERS]


def test_permission_is_asked_then_thanked(assistant: Assistant) -> None:
	command = {"command": "rm -r build", "description": "Supprime build"}
	assistant.on_hook(event("UserPromptSubmit", prompt="supprime le dossier build"))
	assistant.on_hook(event("PreToolUse", tool_name="Bash", tool_input=command, tool_use_id="t1"))
	ask(assistant, "Bash", command)
	assistant.on_hook(event("PreToolUse", tool_name="ToolSearch", tool_input={}, tool_use_id="t2"))
	assistant.on_hook(event("PostToolUse", tool_name="ToolSearch", tool_input={}, tool_response={}, tool_use_id="t2"))
	assert assistant.avatar.expression == "please"

	assistant.on_hook(event("PostToolUse", tool_name="Bash", tool_input=command, tool_response={}, tool_use_id="t1"))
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
	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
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
	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	assistant.on_hook(event("SubagentStart", agent_id="worker"))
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


def test_a_spoken_verdict_answers_the_pending_permission_request(assistant: Assistant, core: list[to_core.ToCore]) -> None:
	number = ask(assistant, "Bash", {"command": "git status"})
	say_it(assistant)
	assistant.permissions.on_verdict(verdict=True)
	assert core == [to_core.Asking(on=True), to_core.Verdict(request=number, allowed=True), to_core.Asking(on=False)]
	assert assistant.avatar.expression == "thanks"


def test_claudes_questions_are_answered_by_voice_one_after_the_other(assistant: Assistant, core: list[to_core.ToCore]) -> None:
	color = {"header": "Color", "question": "Which color?", "options": [{"label": "Red"}, {"label": "Blue"}]}
	checks = {"question": "Which checks?", "multiSelect": True, "options": [{"label": "Tests"}, {"label": "Lint"}]}
	name = {"question": "Which name?", "options": [{"label": "claire"}, {"label": "chan"}]}
	number = ask(assistant, "AskUserQuestion", {"questions": [color, checks, name]})
	assert core == [to_core.Asking(on=True, questions=True)]
	shown = 'Color (1/3): Which color?\n○ Red\n○ Blue\n○ Other: say "other", then your answer\nChat about this: say "no"'
	assert assistant.avatar.bubble.text == shown
	assert not any(line[:1].isdigit() for line in str(assistant.avatar.bubble.source).splitlines())

	say_it(assistant)
	assistant.permissions.on_reply("Je ne sais pas.")
	assistant.permissions.on_reply("La deuxième.")
	assert "(2/3)" in assistant.avatar.bubble.text
	say_it(assistant)
	assistant.permissions.on_reply("Les tests et le lint.")
	say_it(assistant)
	assistant.permissions.on_reply("La trois.")
	say_it(assistant)
	assistant.permissions.on_reply("Non, plutôt Claire Chan.")
	answers = {"Which color?": "Blue", "Which checks?": "Tests, Lint", "Which name?": "Non, plutôt Claire Chan."}
	assert to_core.Verdict(request=number, allowed=True, answers=answers) in core
	assert not assistant.asking


@pytest.mark.parametrize("said", ["Non.", "On en discute.", "La quatre."])
def test_saying_no_to_claudes_questions_refuses_them_to_talk_them_over(
	assistant: Assistant, core: list[to_core.ToCore], said: str,
) -> None:
	question = {"question": "Which color?", "options": [{"label": "Red"}, {"label": "Blue"}]}
	number = ask(assistant, "AskUserQuestion", {"questions": [question]})
	say_it(assistant)
	assistant.permissions.on_reply(said)
	assert verdicts(core) == [(number, False)]
	assert assistant.avatar.bubble.text == "All right, let's talk it over."


def test_a_permission_request_of_another_conversation_waits_for_the_one_she_asks(
	assistant: Assistant, core: list[to_core.ToCore],
) -> None:
	first = ask(assistant, "Bash", {"command": "git push"})
	second = ask(assistant, "Write", {"file_path": "notes.md"}, "Les notes")
	say_it(assistant)
	assistant.permissions.on_verdict(verdict=False)
	assert verdicts(core) == [(first, False)]
	assert assistant.asking
	assert "in Les notes" in assistant.avatar.bubble.text

	say_it(assistant)
	assistant.permissions.on_verdict(verdict=True)
	assert verdicts(core) == [(first, False), (second, True)]


def test_a_permission_answered_on_the_phone_is_no_longer_asked(assistant: Assistant, core: list[to_core.ToCore]) -> None:
	ask(assistant, "Bash", {"command": "git push"})
	second = ask(assistant, "Write", {"file_path": "notes.md"}, "Les notes")
	assistant.permissions.on_settled(second)
	assert not assistant.permissions.waiting
	assistant.permissions.on_settled(assistant.permissions.pending.request if assistant.permissions.pending else 0)
	assert not assistant.asking
	assert assistant.avatar.bubble.text == "Answered from your phone."
	assert verdicts(core) == []


def test_a_second_yes_does_not_answer_the_next_request_before_she_has_said_it(
	assistant: Assistant, core: list[to_core.ToCore],
) -> None:
	first = ask(assistant, "Bash", {"command": "git status"})
	second = ask(assistant, "Bash", {"command": "git push --force"}, "Les tests")
	assistant.permissions.on_verdict(verdict=True)
	assert verdicts(core) == []

	say_it(assistant)
	assistant.permissions.on_verdict(verdict=True)
	assistant.permissions.on_verdict(verdict=True)
	assert verdicts(core) == [(first, True)]
	assert assistant.permissions.window.remainingTime() > SPEECH_WAIT_MS

	say_it(assistant, 3.0)
	assert assistant.permissions.window.interval() == 3000 + 15_000
	assistant.permissions.on_verdict(verdict=True)
	assert verdicts(core) == [(first, True)]
	assistant.permissions.answer_from = 0.0
	assistant.permissions.on_verdict(verdict=True)
	assert verdicts(core) == [(first, True), (second, True)]


def test_a_request_her_voice_takes_no_answer_to_stays_open_and_the_next_one_is_asked(
	assistant: Assistant, core: list[to_core.ToCore],
) -> None:
	assistant.config = assistant.permissions.config = replace(assistant.config, voice=False)
	first = ask(assistant, "Bash", {"command": "git push"})
	second = ask(assistant, "Write", {"file_path": "notes.md"}, "Les notes")
	assert assistant.permissions.window.interval() == 15_000
	assistant.permissions.window.timeout.emit()
	assert verdicts(core) == [(first, None)]
	assert list(assistant.permissions.open) == [first]
	assert assistant.pill.waiting == 1
	assert assistant.asking and "in Les notes" in assistant.avatar.bubble.text

	assistant.permissions.window.timeout.emit()
	assert verdicts(core) == [(first, None), (second, None)]
	assert not assistant.asking
	assert assistant.pill.waiting == 2
	assert assistant.avatar.bubble.text == "No answer yet."


def test_a_click_on_her_asks_the_first_open_request_again_and_a_late_word_answers_nothing(
	assistant: Assistant, core: list[to_core.ToCore],
) -> None:
	assistant.config = assistant.permissions.config = replace(assistant.config, voice=False)
	number = ask(assistant, "Bash", {"command": "git push"})
	assistant.permissions.window.timeout.emit()
	assistant.permissions.on_verdict(verdict=True)
	assert verdicts(core) == [(number, None)]

	assert assistant.permissions.reask()
	assert assistant.asking and assistant.pill.waiting == 0
	assistant.permissions.on_verdict(verdict=True)
	assert verdicts(core) == [(number, None), (number, True)]
	assert not assistant.permissions.reask()


def test_requests_open_in_the_face_that_starts_again_are_shown_and_not_asked_aloud(
	assistant: Assistant, core: list[to_core.ToCore],
) -> None:
	spoken: list[str] = []

	def keep(text: str, _style: int) -> None:
		spoken.append(text)

	assistant.speak.connect(keep)
	number = ask(assistant, "Bash", {"command": "git push"}, "Les notes", open_=True)
	assert not assistant.asking
	assert spoken == [] and core == []
	assert list(assistant.permissions.open) == [number]
	assert assistant.pill.waiting == 1

	assert assistant.permissions.reask()
	assert "git push" in assistant.avatar.bubble.text


def test_requests_left_open_do_not_hold_back_a_change_of_code(assistant: Assistant) -> None:
	freed: list[bool] = []
	assistant.free.connect(lambda: freed.append(True))
	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	ask(assistant, "Bash", {"command": "git push"}, open_=True)
	assistant.leave()
	assert freed == [True]
	assert assistant.pill.isVisible()


def test_she_tells_when_another_conversation_ends_its_turn_but_not_while_she_asks(assistant: Assistant) -> None:
	assistant.on_background("Les tests", "Ils passent tous.", failed=False)
	assert assistant.avatar.bubble.text == "Les tests\nIls passent tous."
	assert assistant.avatar.expression == "present"

	ask(assistant, "Bash", {"command": "git push"})
	assistant.on_background("La météo", "Il pleut.", failed=False)
	assert "Il pleut" not in assistant.avatar.bubble.text


def test_switching_conversation_drops_what_waited_for_the_last_one(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	ask(assistant, "Bash", {"command": "rm -r build"})
	assistant.on_command("ouvre Spotify")
	assistant.on_focus(busy=False)
	assert not assistant.busy
	assistant.permissions.on_verdict(verdict=True)
	assert sent == []


def test_settings_of_a_new_app_restart_it_once_she_is_free(assistant: Assistant, monkeypatch: pytest.MonkeyPatch) -> None:
	restarts: list[bool] = []
	assistant.restart.connect(lambda: restarts.append(True))
	config = Config.load()
	assistant.on_config(config, ["wake"])
	assistant.leave()
	assert restarts == []

	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	assistant.on_config(config, ["prompt"])
	assistant.leave()
	assert restarts == []

	assistant.on_hook(event("Stop", last_assistant_message="C'est rangé."))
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
	assistant.on_hook(event("Stop", last_assistant_message="The tests pass."))
	assistant.on_speaking(((0.0, "e"), (30.0, "")))
	assert said == ["The tests pass."]
	assert assistant.dismiss.remainingTime() > 30_000

	assistant.on_hook(event("UserPromptSubmit", prompt="delete the build folder"))
	ask(assistant, "Bash", {"command": "rm -r build", "description": "Delete it"})
	assistant.on_speaking(((0.0, "e"), (5.0, "")))
	assert not assistant.dismiss.isActive()


def test_a_permission_request_the_core_refused_is_no_longer_asked(assistant: Assistant, core: list[to_core.ToCore]) -> None:
	settled: list[bool] = []
	assistant.permissions.settled.connect(lambda: settled.append(True))
	first = ask(assistant, "Bash", {"command": "git push"})
	second = ask(assistant, "Write", {"file_path": "notes.md"}, "Les notes")
	third = ask(assistant, "Read", {"file_path": "a.md"})
	assistant.on_permission_expired(second, left_open=False)
	assert [request.request for request in assistant.permissions.waiting] == [third]
	assistant.on_permission_expired(first, left_open=False)
	assert settled == [True]
	assert assistant.asking
	say_it(assistant)
	assistant.permissions.on_verdict(verdict=True)
	assert verdicts(core) == [(third, True)]


def test_a_request_left_open_in_the_dialog_holds_the_commands_until_it_is_answered(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.terminal = True
	number = ask(assistant, "Bash", {"command": "git push"})
	assistant.on_permission_expired(number, left_open=True)
	assert not assistant.asking
	assistant.on_command("monte le son")
	assert sent == []
	assistant.on_hook(event("PostToolUse", tool_name="Bash", tool_input={"command": "git push"}, tool_response={}))
	assert sent == ["monte le son"]


def test_a_request_the_core_gives_up_on_is_dropped_from_the_open_ones(assistant: Assistant) -> None:
	assistant.config = assistant.permissions.config = replace(assistant.config, voice=False)
	number = ask(assistant, "Bash", {"command": "git push"})
	assistant.permissions.window.timeout.emit()
	assert assistant.pill.waiting == 1
	assistant.on_permission_expired(number, left_open=False)
	assert assistant.pill.waiting == 0 and not assistant.permissions.open
	assert assistant.avatar.bubble.text == "No answer, so I refused it."


def test_a_dictation_never_brings_her_and_sends_her_away_when_ctrl_joins_the_keys_late(assistant: Assistant) -> None:
	assistant.on_typing()
	assert not assistant.avatar.isVisible()

	assistant.on_hold()
	assistant.on_typing()
	assert not assistant.listening and assistant.avatar.vanishing


def test_commands_typed_into_a_terminal_wait_for_the_question_it_shows(assistant: Assistant) -> None:
	sent = sent_by(assistant)
	assistant.on_hook(event("UserPromptSubmit", prompt="prépare un plan"))
	question = {"questions": [{"question": "Quel dossier ?"}]}
	assistant.on_hook(event("PreToolUse", tool_name="AskUserQuestion", tool_input=question))
	assistant.on_command("mets de la musique")
	assert sent == ["mets de la musique"]

	assistant.terminal = True
	assistant.on_hook(event("PreToolUse", tool_name="ExitPlanMode", tool_input={}))
	assistant.on_command("monte le son")
	assert sent == ["mets de la musique"]
	assistant.on_hook(event("PostToolUse", tool_name="ExitPlanMode", tool_input={}, tool_response={}))
	assert sent == ["mets de la musique", "monte le son"]


def test_a_table_stays_a_table_once_her_voice_starts_saying_it(assistant: Assistant) -> None:
	assistant.on_stop("| Chiffre | Lettre |\n|---|---|\n| 1 | A |")
	assistant.avatar.speak(((0.0, "a"), (0.5, "")))
	assert assistant.avatar.bubble.text.strip() == "Chiffre\tLettre\n1\tA"


def test_while_the_push_to_talk_keys_are_held_she_stays_whatever_the_session_does(assistant: Assistant) -> None:
	freed: list[bool] = []
	assistant.free.connect(lambda: freed.append(True))
	assistant.on_hook(event("UserPromptSubmit", prompt="range le projet"))
	assistant.on_hold()
	assistant.on_hook(event("Stop", last_assistant_message="Le projet est rangé."))
	assistant.on_hook(event("UserPromptSubmit", prompt="Une autre session a fini."))
	assistant.long_task.timeout.emit()
	assistant.dismiss.timeout.emit()
	assert not assistant.pill.isVisible() and freed == []

	assistant.on_release()
	assert assistant.avatar.bubble.text == "One moment..."
	assistant.dismiss.timeout.emit()
	assert assistant.pill.isVisible()


def test_her_assistant_is_freed_once_nobody_holds_it_never_left_to_the_cyclic_gc(
	app: QApplication, monkeypatch: pytest.MonkeyPatch,
) -> None:
	""" A reference cycle would leave her assistant and its timers to the cyclic GC, which runs on whichever thread allocates:
	Qt objects deleted off their thread crash the process later, in whatever runs then. """
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	built = Assistant(avatar_module.Avatar(), pill.Pill(), Config.load())
	held = weakref.ref(built)
	gc.disable()
	try:
		del built
		assert held() is None
	finally:
		gc.enable()

