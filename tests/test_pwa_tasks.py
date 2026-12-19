""" The background commands of a conversation in the page: their list, and the output of the one that is unfolded. """
# Imports
import time
from collections.abc import Generator

import pytest
from pwa_pages import Devtools, launched, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import opened
from test_pwa_page import MOCK
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
ROWS: str = "[...document.querySelectorAll('.tasks details')].map((row) => row.querySelector('summary').innerText).join('|')"
OUTPUT: str = "[...document.querySelectorAll('.task-output pre')].map((block) => block.textContent).join('|')"


# Functions
@pytest.fixture(scope="module")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Generator[Devtools]:
	""" The one headless Chrome of the module, each test opening a page of its own in it. """
	yield from launched(tmp_path_factory)


def task(name: str, command: str, **fields: object) -> JsonDict:
	running = {"description": "", "started": time.time() - 125, "ended": 0, "status": "running", "code": None}
	return {"id": name, "command": command} | running | fields


def test_the_background_commands_show_with_their_time_status_and_output_as_a_terminal_prints_it(chrome: Devtools) -> None:
	now = time.time()
	told = {
		"kind": "tasks", "request": "r1",
		"tasks": [task("b1", "make test", ended=now - 119.5, status="failed", code=2), task("b2", "npm run dev > dev.log")],
		"files": [
			{"path": "C:/tmp/b2.output", "text": "\x1b[32mready\x1b[0m\r\n10%\r50%\r100%\n", "skipped": 0},
			{"path": "D:/site/dev.log", "text": "GET /", "skipped": 1_800_000},
		],
	}
	server = serve({"/api/conversations/c1/tasks": told, "/api/conversations/c1/events": []}, MOCK)
	with opened(chrome, server, touch=True) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run("import('/static/js/state.js').then(({ state }) => state.conversations.size)"), "the hello")
		page.run("document.getElementById('tasks').click()")
		eventually(lambda: page.run("document.querySelectorAll('.tasks details').length === 2"), "both commands")
		newest, oldest = str(page.run(ROWS)).split("|")
		assert newest.startswith("npm run dev > dev.log\nRunning \u00b7 2m ")
		assert oldest.startswith("make test\nFailed (2) \u00b7 5s \u00b7 ")

		page.run("document.querySelector('.tasks summary').click()")
		eventually(lambda: page.run(OUTPUT), "the output of the one unfolded")
		assert page.run(OUTPUT) == "ready\n100%\n|GET /"
		assert page.run("document.querySelectorAll('.task-output p')[1].textContent") == (
			"Only the end is shown: the first 1800 kB are left out."
		)
		width = "document.querySelector('.tasks-dialog').scrollWidth <= document.querySelector('.tasks-dialog').clientWidth"
		assert page.run(width)
		page.run("document.querySelector('.tasks-dialog > button').click()")
		eventually(lambda: page.run("!document.querySelector('.tasks-dialog')"), "the dialog to close")


def test_the_dialog_says_why_it_lists_nothing_when_the_hub_cannot_tell(chrome: Devtools) -> None:
	server = serve({"/api/conversations/c1/events": []}, MOCK)
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run("import('/static/js/state.js').then(({ state }) => state.conversations.size)"), "the hello")
		page.run("document.getElementById('tasks').click()")
		eventually(lambda: page.run("document.querySelector('.tasks-dialog p').textContent === '404'"), "the failure told")

