""" The line under a conversation that works: since when, how many steps, which sister sessions run and what it does now. """
# Imports
import re
from collections.abc import Generator

import pytest
from pwa_pages import Devtools, launched, loaded, serve
from test_pwa_gestures import opened
from test_pwa_page import MOCK
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
PROGRESS: str = "document.querySelector('.typing .progress').textContent"


# Functions
@pytest.fixture(scope="module")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Generator[Devtools]:
	""" The one headless Chrome of the module, each test opening a page of its own in it. """
	yield from launched(tmp_path_factory)


def test_a_working_conversation_shows_its_time_steps_sister_sessions_and_current_step(chrome: Devtools) -> None:
	server = serve({"/api/conversations/c1/events": []}, MOCK)
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run("import('/static/js/state.js').then(({ state }) => state.conversations.size)"), "the hello")
		page.run("""(async () => {
			const { state } = await import("/static/js/state.js");
			const { renderThread } = await import("/static/js/thread.js");
			const now = Date.now() / 1000;
			state.events.set("c1", [
				{ id: 1, kind: "prompt", text: "Go", at: now - 128 },
				{ id: 2, kind: "tool", tool: "Bash", input: { command: "ls", description: "List files" }, at: now - 60 },
			]);
			state.conversations.get("child-1").child = "running";
			state.busy.add("c1");
			renderThread();
		})()""")
		assert re.fullmatch(r"2m \ds · 1 step · 1 sister session running · List files", str(page.run(PROGRESS)))

		page.run("import('/static/js/state.js').then(({ state }) => state.events.get('c1').pop())")
		eventually(lambda: str(page.run(PROGRESS)).endswith("Thinking"), "the line to tick again with nothing but the request")
		assert re.fullmatch(r"2m \ds · 1 sister session running · Thinking", str(page.run(PROGRESS)))

