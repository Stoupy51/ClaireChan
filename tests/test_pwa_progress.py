""" The line under a conversation that works: since when, its tokens and steps, the commands and sister sessions running,
and what it does now. """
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


def test_a_working_conversation_shows_its_time_tokens_steps_commands_sister_sessions_and_current_step(chrome: Devtools) -> None:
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
			state.loaded.add("c1");
			renderThread();
		})()""")
		assert re.fullmatch(r"2m \ds · 1 step · 1 sister session running · List files", str(page.run(PROGRESS)))

		page.run("import('/static/js/state.js').then(({ state }) => state.events.get('c1').pop())")
		eventually(lambda: str(page.run(PROGRESS)).endswith("Thinking"), "the line to tick again with nothing but the request")
		assert re.fullmatch(r"2m \ds · 1 sister session running · Thinking", str(page.run(PROGRESS)))

		tell = "window.__socket.onmessage({ data: JSON.stringify({ kind: 'event', conversation: 'c1', event: %s }) })"
		page.run(tell % "{ kind: 'live', tokens: 4210, tasks: 1 }")
		eventually(lambda: "4.2K tokens" in str(page.run(PROGRESS)), "the line to tell the tokens")
		expected = r"2m \ds · 4.2K tokens · 1 task running · 1 sister session running · Thinking"
		assert re.fullmatch(expected, str(page.run(PROGRESS)))
		page.run(tell % "{ id: 9, kind: 'prompt', text: 'Next', at: Date.now() / 1000 }")
		assert re.fullmatch(r"\ds · 1 task running · 1 sister session running · Thinking", str(page.run(PROGRESS)))

