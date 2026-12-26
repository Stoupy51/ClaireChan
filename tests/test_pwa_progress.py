""" The line under a conversation that works: since when, its tokens and steps, the commands and sister sessions running,
and what it does now. """
# Imports
import re

import pytest
from pwa_pages import Devtools, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import CONTEXT, Gestures, driven, opened, tell
from test_pwa_page import MOCK
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
PROGRESS: str = "document.querySelector('.typing .progress').textContent"
TELL: str = "window.__socket.onmessage({ data: JSON.stringify({ kind: 'event', conversation: '%s', event: %s }) })"
SENT: str = "(window.__sent || []).filter(({ kind }) => ['background', 'prompt'].includes(kind))"
BUTTON: str = "document.querySelector('.typing .to-background:not([hidden])')"
HISTORY: list[JsonDict] = [
	{"id": 0, "kind": "prompt", "text": "Write it", "at": 1}, {"id": 0.5, "kind": "reply", "text": "Done.", "at": 2},
]


# Functions
def start(page: Devtools, port: int, conversation: str) -> None:
	""" Opens a conversation of the page and waits for its history. """
	loaded(page, f"http://127.0.0.1:{port}/?perf#conversation={conversation}")
	ready = f"import('/static/js/state.js').then(({{ state }}) => state.loaded.has('{conversation}') && state.current)"
	eventually(lambda: page.run(ready) == conversation, "the conversation to open")


def cut(page: Gestures) -> object:
	""" Whether something of the line under the thread leaves the screen or its button is squeezed on two lines. """
	return page.run(f"""(() => {{
		const box = {BUTTON}.getBoundingClientRect();
		return box.right > innerWidth || box.height > 34 || document.documentElement.scrollWidth > innerWidth;
	}})()""")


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
				{ id: 2, kind: "said", text: "I look.", at: now - 90 },
				{ id: 3, kind: "tool", tool: "Bash", input: { command: "ls", description: "List files" }, at: now - 60 },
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

		page.run(TELL % ("c1", "{ kind: 'live', tokens: 4210, tasks: 1 }"))
		eventually(lambda: "4.2K tokens" in str(page.run(PROGRESS)), "the line to tell the tokens")
		expected = r"2m \ds · 4.2K tokens · 1 task running · 1 sister session running · Thinking"
		assert re.fullmatch(expected, str(page.run(PROGRESS)))
		page.run(TELL % ("c1", "{ id: 9, kind: 'prompt', text: 'Next', at: Date.now() / 1000 }"))
		assert re.fullmatch(r"\ds · 1 task running · 1 sister session running · Thinking", str(page.run(PROGRESS)))


@pytest.mark.parametrize(("screen", "conversation"), [("phone", "c1"), ("desktop", "child-1")])
def test_a_command_that_lasts_can_be_left_to_run_in_the_background(chrome: Devtools, screen: str, conversation: str) -> None:
	server = serve({f"/api/conversations/{conversation}/events": HISTORY}, MOCK)
	with opened(chrome, server, touch=screen == "phone") as page:
		start(page, server.server_port, conversation)
		call = "{ id: %d, kind: 'tool', tool: '%s', input: %s, at: Date.now() / 1000 - %d }"
		wait = "{ command: 'sleep 200', description: 'Wait for the whole cut of the film before the next step' }"
		page.run(TELL % (conversation, "{ id: 1, kind: 'prompt', text: 'Go', at: Date.now() / 1000 - 200 }"))
		apart = "{ run_in_background: true }"
		for tool, tool_input, ago in (("Bash", wait, 0), ("Read", "{}", 60), ("shell", wait, 60), ("Bash", apart, 60)):
			page.run(TELL % (conversation, call % (2, tool, tool_input, ago)))
			assert not page.run(f"Boolean({BUTTON})"), (tool, tool_input, ago)

		page.run(TELL % (conversation, call % (3, "Bash", wait, 1)))
		eventually(lambda: page.run(f"Boolean({BUTTON})"), "the button of a command that lasts")
		assert not cut(page)
		page.press(BUTTON)
		assert page.run(SENT) == [{"kind": "background", "conversation": conversation}]
		assert not page.run(f"Boolean({BUTTON})") and str(page.run(PROGRESS)).endswith("Thinking")

		page.run(TELL % (conversation, call % (4, "Agent", "{}", 60)))
		assert page.run(f"Boolean({BUTTON})")


@pytest.mark.parametrize("screen", ["phone", "desktop"])
def test_a_sister_session_at_rest_becomes_a_conversation_from_its_header(chrome: Devtools, screen: str) -> None:
	server = serve({"/api/conversations/child-1/events": HISTORY}, MOCK)
	listed = "window.__socket.onmessage({ data: JSON.stringify({ kind: 'conversation', id: 'child-1', title: 'Skills pack', %s }) })"
	button = "document.querySelector('#promote:not([hidden])')"
	with opened(chrome, server, touch=screen == "phone") as page:
		start(page, server.server_port, "child-1")
		page.run(listed % "runner: 'pc', updated: 3, child: 'running'")
		assert not page.run(f"Boolean({button})")
		page.run(listed % "runner: 'pc', updated: 3, child: 'done'")
		if screen == "phone":
			page.press("document.querySelector('#more')")
		page.press(button)
		assert page.run("window.__sent.filter(({ kind }) => kind === 'promote')") == [{"kind": "promote", "conversation": "child-1"}]

		page.run(listed % "runner: 'pc', updated: 3, child: ''")
		assert not page.run(f"Boolean({button})")
		assert page.run("[document.querySelector('.child-prompt'), document.querySelector('#listen').hidden]") == [None, False]
		assert "Skills pack" in str(page.run("document.querySelector('#list').textContent"))
		assert "Skills pack" not in str(page.run("document.querySelector('#children').textContent"))


def test_the_end_of_a_background_command_shows_whole_and_an_agent_s_report_folded(chrome: Devtools) -> None:
	note = "<task-notification>\n<summary>%s</summary>\n%s</task-notification>"
	ends = (note % ("Background command \"Film\" completed (exit code 0)", ""), note % ("Agent done", "<result>Long.</result>\n"))
	history: list[JsonDict] = [{"id": at, "kind": "prompt", "text": text, "at": at} for at, text in enumerate(ends, start=1)]
	server = serve({"/api/conversations/c1/events": history}, MOCK)
	with opened(chrome, server) as page:
		start(page, server.server_port, "c1")
		assert page.run("[...document.querySelectorAll('#thread details.agent')].map((card) => card.open)") == [True, False]


def test_a_turn_that_ends_without_a_word_adds_nothing_to_its_thread_nor_marks_its_conversation_unread(chrome: Devtools) -> None:
	server = serve({"/api/conversations/c": HISTORY}, MOCK)
	with opened(chrome, server) as page:
		start(page, server.server_port, "c1")
		for conversation in ("c1", "c2"):
			page.run(TELL % (conversation, "{ id: 1, kind: 'prompt', text: 'Go', at: Date.now() / 1000 }"))
			page.run(TELL % (conversation, "{ id: 2, kind: 'reply', text: '', at: Date.now() / 1000 }"))
		assert page.run("document.querySelectorAll('#thread .msg.hers').length") == 1
		assert not page.run("Boolean(document.querySelector('.typing'))")
		assert page.run("import('/static/js/state.js').then(({ state }) => [...state.unread])") == []


def test_compacting_a_sister_session_shows_at_once_until_it_is_done(chrome: Devtools) -> None:
	server = serve({"/api/conversations/child-1/events": HISTORY}, MOCK)
	with opened(chrome, server) as page:
		start(page, server.server_port, "child-1")
		page.run("localStorage.setItem('claire.skip-confirm.compactConversation', '1')")
		page.run("import('/static/js/context.js').then(({ renderContext }) => renderContext())")
		page.run("[...document.querySelectorAll('.context-action')].find((node) => node.textContent === 'Compact').click()")

		eventually(lambda: page.run("Boolean(document.querySelector('.typing'))"), "the sister session to show at work")
		assert re.fullmatch(r"\ds · Compacting the conversation", str(page.run(PROGRESS)))
		assert page.run(SENT) == [{"kind": "prompt", "conversation": "child-1", "text": "/compact", "images": []}]
		thread = "document.getElementById('thread').textContent.split('/compact').length - 1"
		assert page.run(thread) == 1

		page.run(TELL % ("child-1", "{ id: 3, kind: 'prompt', text: '/compact', at: Date.now() / 1000 }"))
		page.run(TELL % ("child-1", "{ id: 4, kind: 'reply', text: 'Conversation compacted.', at: Date.now() / 1000 }"))
		assert page.run(thread) == 1
		assert not page.run("Boolean(document.querySelector('.typing'))")


def test_a_turn_that_ends_fills_the_ring_and_has_the_context_measured_only_for_an_open_panel(chrome: Devtools) -> None:
	ended: JsonDict = {"kind": "usage", "conversation": "c1", "context": 500_000, "heavy": True}
	asked = "window.__sent.splice(0).filter(({ kind }) => kind === 'context').length"
	with driven(chrome, HISTORY, ".msg", touch=False) as page:
		tell(page, CONTEXT)
		page.run(asked)
		tell(page, ended)
		assert "50" in str(page.run("document.getElementById('toggle-context').title"))
		assert page.run(asked) == 0

		page.press("document.querySelector('#toggle-context')")
		assert page.run(asked) == 1
		tell(page, ended)
		assert page.run(asked) == 1


def test_a_sister_session_of_the_server_is_listed_with_its_machine_and_is_stopped_from_its_page(chrome: Devtools) -> None:
	mock = MOCK.replace('machines: { pc: "PC" }', 'machines: { pc: "PC", server: "LinuxSrv" }')
	mock += 'localStorage.setItem("claire.lang", "fr");'
	server = serve({"/api/conversations/child-1/events": HISTORY}, mock)
	with opened(chrome, server) as page:
		start(page, server.server_port, "child-1")
		tell(page, {
			"kind": "conversation", "id": "child-1", "title": "Inventaire", "runner": "server", "child": "running", "updated": 3,
			"cwd": "", "session": "s2", "account": "",
		})
		listed = str(page.run("document.querySelector('#children').textContent"))
		assert "Inventaire" in listed and "en cours" in listed
		assert "LinuxSrv" in str(page.run("document.querySelector('#where').textContent"))

		page.run("import('/static/js/conversations.js').then(({ prompt }) => prompt('Encore', []))")
		assert "Encore" in str(page.run("document.querySelector('#thread').textContent"))
		page.press("document.querySelector('#stop:not([hidden])')")
		asked = "window.__sent.map((each) => each.kind + each.conversation).filter((each) => /^(prompt|stop)/.test(each))"
		assert page.run(asked) == ["promptchild-1", "stopchild-1"]


def test_a_message_a_sister_session_refused_leaves_it_at_rest(chrome: Devtools) -> None:
	server = serve({"/api/conversations/child-1/events": HISTORY}, MOCK)
	with opened(chrome, server) as page:
		start(page, server.server_port, "child-1")
		page.run("import('/static/js/conversations.js').then(({ prompt }) => prompt('Again', []))")
		assert re.fullmatch(r"\ds · Thinking", str(page.run(PROGRESS)))
		page.run(TELL % ("child-1", "{ id: 2, kind: 'failed', text: 'The session is closed.', at: Date.now() / 1000 }"))
		assert not page.run("Boolean(document.querySelector('.typing'))")

