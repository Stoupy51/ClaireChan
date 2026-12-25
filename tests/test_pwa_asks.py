""" The cards of the permission requests in the thread, driven in a headless Chrome. """
# Imports
import pytest
from pwa_pages import Devtools
from stouputils.typing import JsonDict
from test_pwa_gestures import driven, tell

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
def test_a_request_keeps_its_buttons_while_other_calls_run_beside_it_until_the_turn_goes_on(chrome: Devtools) -> None:
	request: JsonDict = {"kind": "asked", "at": 1, "request": "r1", "tool": "Read", "input": {"file_path": "a.py"}}
	history: list[JsonDict] = [
		{"id": 1, "kind": "tool", "at": 1, "tool": "Read", "input": {"file_path": "a.py"}, "use": "t1"},
		{"id": 2} | request,
		{"id": 3, "kind": "tool", "at": 1, "tool": "Bash", "input": {"command": "ls"}, "use": "t2"},
	]
	happened: JsonDict = {"kind": "event", "conversation": "c1"}
	buttons = "[...document.querySelectorAll('.ask')].map((card) => card.querySelectorAll('.buttons button').length)"
	with driven(chrome, history, ".ask", touch=False) as page:
		assert page.run(buttons) == [2]
		tell(page, happened | {"event": {"id": 4} | request | {"request": "r2"}})
		tell(page, happened | {"event": {"id": 5, "kind": "result", "use": "t2", "failed": True, "text": "", "images": []}})
		assert page.run(buttons) == [2, 2]
		page.press("document.querySelector('.ask .no')")
		assert page.run(buttons) == [0, 2]
		assert page.state()["verdicts"] == [{"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": False}]
		tell(page, happened | {"event": {"id": 6} | request | {"request": "r3"}})
		tell(page, happened | {"event": {"id": 7, "kind": "answered", "at": 3, "request": "r2"}})
		assert page.run(buttons) == [0, 0, 2]
		tell(page, happened | {"event": {"id": 8, "kind": "said", "at": 3, "text": "I need to read it."}})
		assert page.run(buttons) == [0, 0, 2]
		tell(page, happened | {"event": {"id": 9, "kind": "result", "use": "t1", "failed": False, "text": "", "images": []}})
		tell(page, happened | {"event": {"id": 10, "kind": "said", "at": 4, "text": "Read."}})
		assert page.run(buttons) == [0, 0, 0]


def test_a_request_of_a_sister_session_stays_open_until_its_machine_says_it_waits_no_more(chrome: Devtools) -> None:
	history: list[JsonDict] = [
		{"id": 1, "kind": "tool", "at": 1, "tool": "Agent", "input": {"description": "Tests"}, "use": "t1"},
		{"id": 2, "kind": "asked", "at": 2, "request": "r1", "tool": "Read", "input": {"file_path": "a.py"}},
	]
	happened: JsonDict = {"kind": "event", "conversation": "c1"}
	buttons = "document.querySelectorAll('.ask .buttons button').length"
	with driven(chrome, history, ".ask", touch=False) as page:
		tell(page, {
			"kind": "conversation", "id": "c1", "title": "Tests", "runner": "pc", "account": "default", "updated": 3, "cwd": "",
			"session": "s1", "child": "running", "model": "opus", "effort": "high",
		})
		# One of its agents waits while the session itself goes on
		tell(page, happened | {"event": {"id": 3, "kind": "result", "use": "t1", "failed": False, "text": "", "images": []}})
		tell(page, happened | {"event": {"id": 4, "kind": "said", "at": 3, "text": "An agent runs the tests."}})
		assert page.run(buttons) == 2

		page.press("document.querySelector('.ask .no')")
		assert page.run(buttons) == 0
		# Its machine could not answer: the request still waits
		tell(page, happened | {"event": {"id": 5, "kind": "failed", "at": 4, "text": "Its terminal did not open."}})
		assert page.run(buttons) == 2
		tell(page, happened | {"event": {"id": 6, "kind": "answered", "at": 5, "request": "r1"}})
		assert page.run(buttons) == 0

