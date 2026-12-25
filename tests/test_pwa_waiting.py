""" The mark of the prompts Claude Code has not read yet, in the thread of a headless Chrome. """
# Imports
import json

import pytest
from pwa_pages import QUESTIONS_MOCK, Devtools
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, tell
from test_pwa_interface import C1, box, hub_page

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
HISTORY: list[JsonDict] = [
	{"id": 1, "kind": "prompt", "text": "go on", "at": 1},
	{"id": 2, "kind": "said", "text": "Running the tests.", "at": 2},
	{"id": 3, "kind": "prompt", "text": "Look at this", "at": 3},
	{"id": 4, "kind": "prompt", "text": "go on", "at": 4},
]
LAST: str = "document.querySelector('[data-event=\"4\"]')"
MARKED: str = """JSON.stringify([...document.querySelectorAll("#thread [data-waiting]")].map((node) =>
	[node.closest("[data-event]").dataset.event, node.dataset.waiting]))"""


# Functions
def happens(page: Gestures, **event: object) -> None:
	tell(page, {"kind": "event", "conversation": "c1", "event": {"id": 0, "at": 5} | event})


def marked(page: Gestures) -> list[list[str]]:
	return json.loads(str(page.run(MARKED)))


@pytest.mark.parametrize(("width", "height"), [(390, 844), (820, 1180), (1180, 820)])
def test_a_prompt_claude_code_keeps_for_later_says_it_was_not_read_until_it_is(chrome: Devtools, width: int, height: int) -> None:
	mock = QUESTIONS_MOCK + 'localStorage.setItem("claire.lang", "fr"); hello.busy = ["c1"];'
	with hub_page(chrome, {C1: HISTORY}, mock=mock) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 2, "mobile": True})
		page.frames()
		before = box(page, LAST)["height"]
		happens(page, kind="live", tokens=900, tasks=0, waiting=["Look at this (pictures: C:\\captures\\pasted-1.png)", "go on"])
		assert marked(page) == [["3", "Pas encore lu"], ["4", "Pas encore lu"]]
		assert box(page, LAST)["height"] > before + 12

		# An event of the turn draws the end of the thread again
		happens(page, id=5, kind="said", text="They pass.")
		assert [event for event, _ in marked(page)] == ["3", "4"]
		happens(page, kind="live", tokens=950, tasks=0, waiting=["go on"])
		assert [event for event, _ in marked(page)] == ["4"]

		happens(page, id=6, kind="reply", text="Done.")
		assert marked(page) == []
		assert page.run("window.__errors") == []

