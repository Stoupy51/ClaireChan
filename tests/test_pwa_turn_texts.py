""" What the model writes during a turn as the thread shows it, its texts and its reasoning, in a headless Chrome. """
# Imports
import json

import pytest
from pwa_pages import Devtools
from stouputils.typing import JsonDict
from test_pwa_gestures import driven, tell
from test_pwa_interface import command
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
def test_a_note_right_before_the_reply_shows_and_the_reply_told_in_pieces_shows_once(chrome: Devtools) -> None:
	note: JsonDict = {"id": 14, "kind": "said", "text": "One file left to check.", "at": 14}
	pieces: JsonDict = {"id": 17, "kind": "said", "text": "All pass.\nThe tests ran.", "at": 17}
	replies = [{"id": number, "kind": "reply", "text": "The tests ran.\nAll pass.", "at": number} for number in (15, 18)]
	with driven(chrome, [command(13), note, replies[0], command(16), pieces, replies[1]], ".hers", touch=True) as phone:
		texts = "[...document.querySelectorAll('.interim')].map((node) => node.querySelector('p').textContent)"
		assert phone.run(texts) == ["One file left to check."]


def test_the_reasoning_of_a_turn_is_folded_with_its_tool_calls_and_a_tap_shows_it(chrome: Devtools) -> None:
	thought: JsonDict = {"id": 13, "kind": "thought", "text": "The user wants **both** suites of `tests` run.", "at": 13}
	reply: JsonDict = {"id": 15, "kind": "reply", "text": "All pass.", "at": 15}
	with driven(chrome, [thought, command(14), reply], ".hers", touch=True) as phone:
		assert phone.run("document.querySelectorAll('.steps').length") == 1
		assert phone.run("document.querySelector('.steps summary .step-text').textContent") == "Thought, ran a command"
		assert "both" not in str(phone.run("document.getElementById('thread').innerText"))

		phone.run("document.querySelector('.steps summary').click()")
		eventually(lambda: phone.run("!!document.querySelector('.steps .thought')"), "the reasoning")
		assert phone.run("document.querySelector('.steps .thought').innerText") == "The user wants both suites of tests run."

		# Read in the transcript, the last reasoning of a turn may come after its reply
		tell(phone, {"kind": "event", "conversation": "c1", "event": {"id": 16, "kind": "thought", "text": "All done.", "at": 16}})
		eventually(lambda: phone.run("document.querySelectorAll('.steps').length") == 2, "the late reasoning")
		assert phone.run("!document.querySelector('.steps.live') && !document.querySelector('.typing')")

		tell(phone, {"kind": "event", "conversation": "c1", "event": {"id": 17, "kind": "prompt", "text": "Go on.", "at": 17}})
		tell(phone, {"kind": "event", "conversation": "c1", "event": {"id": 18, "kind": "thought", "text": "What is left?", "at": 18}})
		eventually(lambda: phone.run("!!document.querySelector('.steps.live')"), "the reasoning of the turn that runs")
		assert phone.run("document.querySelector('.steps.live .step-text').textContent") == "Thinking"
		assert json.loads(str(phone.run("JSON.stringify(window.__errors)"))) == []


def test_a_pipe_escaped_in_a_table_is_text_of_its_cell(chrome: Devtools) -> None:
	table = "| Type | Meaning |\n|---|---|\n| `str \\| None` | text \\| nothing |\n| a | b \\|"
	with driven(chrome, [{"id": 13, "kind": "reply", "text": table, "at": 13}], "table", touch=True) as phone:
		cells = phone.run("[...document.querySelectorAll('.msg tr')].map((row) => [...row.children].map((cell) => cell.textContent))")
		assert cells == [["Type", "Meaning"], ["str | None", "text | nothing"], ["a", "b |"]]


def test_a_cut_turn_the_app_takes_up_again_is_not_shown_as_a_sister_sessions_report(chrome: Devtools) -> None:
	report: JsonDict = {"id": 13, "kind": "prompt", "text": "The session is done.", "origin": "child", "at": 13}
	again: JsonDict = {"id": 14, "kind": "prompt", "text": "Go on with that turn.", "origin": "app", "at": 14}
	with driven(chrome, [report, again], ".written", touch=True) as phone:
		labels = phone.run("[...document.querySelectorAll('.written .from span')].map((node) => node.textContent)")
		assert labels == ["Sister session", "Cut turn taken up again"]

