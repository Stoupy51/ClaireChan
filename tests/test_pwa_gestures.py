""" The cards of questions and the marks of corrected prompts, driven in a headless Chrome with the mouse, a finger and the keys. """
# Imports
import json
import subprocess
import time
from collections.abc import Generator
from contextlib import contextmanager
from http.server import ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from pwa_pages import CHECKS, CHROME, COLOR, EVENTS, QUESTIONS_MOCK, asked, browser, serve
from stouputils.typing import JsonDict
from waiting import eventually
from websockets.sync.client import ClientConnection, connect

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
class Gestures:
	""" A card of questions in a headless Chrome, driven over its DevTools protocol as a user drives it: a tap of a finger on
	a phone (`touch`) or a click of the mouse, and keys pressed one by one, so that what cancels a touch or a key fails here. """

	def __init__(self, socket: ClientConnection, touch: bool) -> None:
		self.socket, self.touch, self.sent = socket, touch, 0

	def call(self, method: str, params: JsonDict | None = None) -> JsonDict:
		self.sent += 1
		self.socket.send(json.dumps({"id": self.sent, "method": method, "params": params or {}}))
		while (message := json.loads(self.socket.recv(timeout=30))).get("id") != self.sent:
			pass  # An event of the page, not the answer
		assert "error" not in message, message
		return message["result"]

	def run(self, script: str) -> Any:
		result = self.call("Runtime.evaluate", {"expression": script, "returnByValue": True, "awaitPromise": True})
		assert "exceptionDetails" not in result, result
		return result["result"].get("value")

	def frames(self) -> None:
		""" Waits for the page to draw twice, which settles what an input or a message of the hub moved. """
		self.run("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")

	def tap(self, text: str, place: int = 0, on_mark: bool = False) -> None:
		""" Touches the `place`th choice whose label is `text`, the field's being "...", in its middle or on its mark. """
		self.press(f"""(() => {{
			const node = choices().filter((each) => label(each) === {json.dumps(text)})[{place}];
			node.scrollIntoView({{ block: "center" }});
			return {json.dumps(on_mark)} ? node.querySelector(".mark") : node;
		}})()""")

	def middle(self, node: str) -> tuple[float, float]:
		""" The middle of the element the script `node` gives, in the page's pixels. """
		x, y = self.run(f"""(() => {{
			const box = ({node}).getBoundingClientRect();
			return [box.x + box.width / 2, box.y + box.height / 2];
		}})()""")
		return x, y

	def hover(self, node: str | None) -> None:
		""" Moves the mouse onto the middle of the element the script `node` gives, or to the page's corner for `None`. """
		x, y = self.middle(node) if node else (1, 1)
		self.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
		self.frames()

	def press(self, node: str) -> None:
		""" Taps or clicks the middle of the element the script `node` gives. """
		x, y = self.middle(node)
		if self.touch:
			self.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
			self.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
		else:
			for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
				self.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})
		self.frames()

	def type(self, text: str) -> None:
		""" Types `text` where the focus is: a key of the PC's keyboard per letter, or as a phone's keyboard composes it. """
		for letter in text:
			if self.touch:
				self.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", "key": "Unidentified", "windowsVirtualKeyCode": 229})
				self.call("Input.insertText", {"text": letter})
			else:
				self.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": letter, "text": letter, "unmodifiedText": letter})
			self.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": letter})

	def enter(self) -> None:
		keys: JsonDict = {"key": "Enter", "code": "Enter", "windowsVirtualKeyCode": 13}
		self.call("Input.dispatchKeyEvent", {"type": "keyDown", "text": "\r"} | keys)
		self.call("Input.dispatchKeyEvent", {"type": "keyUp"} | keys)
		self.frames()

	def rerender(self) -> None:
		""" A message of the hub that draws the thread again, the card with it. """
		self.run('window.__socket.onmessage({ data: JSON.stringify({ kind: "queue", conversation: "c1", items: [] }) })')
		self.frames()

	def state(self) -> JsonDict:
		""" The labels of the choices picked, the text of each field, whether one has the focus, and what was sent. """
		return self.run("""({
			picked: [...document.querySelectorAll(".ask .picked")].map(label),
			typed: [...document.querySelectorAll(".ask .own-answer input")].map((field) => field.value),
			focused: document.activeElement?.matches(".ask .own-answer input") ?? false,
			sendable: !document.querySelector(".ask .send")?.disabled,
			verdicts: (window.__sent || []).filter((each) => each.kind === "verdict"),
			errors: window.__errors,
		})""")


@contextmanager
def gestures_on_the_card(chrome: Gestures, questions: list[JsonDict], touch: bool) -> Generator[Gestures]:
	""" The card of a call asking `questions`, in a page that emulates a phone and its touch screen when `touch`. """
	with driven(chrome, [asked(questions)], ".ask .option", touch) as driver:
		yield driver


@contextmanager
def driven(chrome: Gestures, events: list[JsonDict], ready: str, touch: bool) -> Generator[Gestures]:
	""" The thread of the conversation c1 whose history is `events`, once it shows `ready`, in a page driven over the
	DevTools protocol, which emulates a phone and its touch screen when `touch`. """
	server = serve({"/api/conversations/c1/events": events}, QUESTIONS_MOCK)
	with opened(chrome, server, touch) as driver:
		driver.call("Page.navigate", {"url": f"http://127.0.0.1:{server.server_port}/"})
		eventually(
			lambda: driver.run(f"document.querySelectorAll({json.dumps(ready)}).length && settled()"), f"the thread to show {ready}",
		)
		driver.frames()  # The thread's ResizeObserver scrolls it too, at the next frame
		yield driver


@contextmanager
def opened(chrome: Gestures, server: ThreadingHTTPServer, touch: bool = False) -> Generator[Gestures]:
	""" A blank page in a browsing context of its own in the `chrome` of the module, driven over its DevTools protocol.
	No cookie, storage or service worker of another test reaches it. Stops `server` and drops the context at the end. """
	context = chrome.call("Target.createBrowserContext")["browserContextId"]
	try:
		target = chrome.call("Target.createTarget", {"url": "about:blank", "browserContextId": context})["targetId"]
		port = chrome.socket.remote_address[1]
		with connect(f"ws://127.0.0.1:{port}/devtools/page/{target}", max_size=None) as socket:
			driver = Gestures(socket, touch)
			if touch:
				phone: JsonDict = {"width": 390, "height": 844, "deviceScaleFactor": 3, "mobile": True}
				driver.call("Emulation.setDeviceMetricsOverride", phone)
				driver.call("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
			yield driver
	finally:
		chrome.call("Target.disposeBrowserContext", {"browserContextId": context})
		server.shutdown()
		server.server_close()


@pytest.fixture(scope="module")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Generator[Gestures]:
	""" The one headless Chrome of the module, driven over the DevTools socket of the browser itself. """
	profile = tmp_path_factory.mktemp("chrome")
	process = subprocess.Popen([browser(), *CHROME, f"--user-data-dir={profile}", "--remote-debugging-port=0", "about:blank"])
	try:
		port, path = eventually(lambda: devtools_address(profile), "Chrome to write the address of its DevTools")
		with connect(f"ws://127.0.0.1:{port}{path}", max_size=None) as socket:
			yield Gestures(socket, touch=False)
	finally:
		process.kill()
		process.wait(timeout=30)


def devtools_address(profile: Path) -> tuple[str, ...]:
	""" The port Chrome's DevTools listen on and the path of its browser socket, or nothing until Chrome has written them into
	`profile`, which Windows refuses to read while Chrome writes it. """
	try:
		lines = (profile / "DevToolsActivePort").read_text().splitlines()
	except OSError:
		return ()
	return tuple(lines[:2]) if len(lines) > 1 else ()


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
def test_a_single_answer_keeps_one_choice_picked_the_field_included(chrome: Gestures, touch: bool) -> None:
	with gestures_on_the_card(chrome, [COLOR], touch) as card:
		card.tap("Blue")
		assert card.state()["picked"] == ["Blue"]
		card.tap("...")
		assert (card.state()["picked"], card.state()["focused"]) == (["..."], True)
		card.type("Dark green")
		assert (card.state()["typed"], card.state()["sendable"]) == (["Dark green"], True)
		card.tap("Chat about this")
		assert card.state()["picked"] == ["Chat about this"]
		card.tap("...", on_mark=True)
		assert (card.state()["picked"], card.state()["typed"]) == (["..."], ["Dark green"])
		card.tap("Red")
		assert card.state()["picked"] == ["Red"]
		card.tap("...")
		card.tap("Send")
		state = card.state()
	assert state["errors"] == []
	assert state["verdicts"] == [{
		"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": True, "answers": {"Which color?": "Dark green"},
	}]


def test_enter_in_the_field_sends_what_the_keyboard_typed(chrome: Gestures) -> None:
	with gestures_on_the_card(chrome, [COLOR], touch=False) as card:
		card.tap("Red")
		card.tap("...")
		card.type("Gold")
		card.enter()
		state = card.state()
	assert state["verdicts"][0]["answers"] == {"Which color?": "Gold"}


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
def test_several_answers_add_the_field_and_chat_about_this_unpicks_them(chrome: Gestures, touch: bool) -> None:
	with gestures_on_the_card(chrome, [CHECKS], touch) as card:
		card.tap("Tests")
		card.tap("Lint")
		card.tap("...")
		card.type("Docs")
		assert card.state()["picked"] == ["Tests", "Lint", "..."]
		card.tap("Chat about this")
		assert card.state()["picked"] == ["Chat about this"]
		card.tap("Tests")
		card.tap("...")
		assert card.state()["picked"] == ["Tests", "..."]
		card.tap("Send")
		state = card.state()
	assert state["verdicts"][0]["answers"] == {"Which checks?": "Tests, Docs"}


def test_each_answer_wears_a_round_mark_for_one_answer_and_a_square_one_for_several(chrome: Gestures) -> None:
	""" The mark opens the row in a column of its own, in the middle of the row, description included.
	Chat about this hides its mark, so that its label lines up with the labels of the answers. """
	with gestures_on_the_card(chrome, [COLOR, CHECKS], touch=True) as card:
		card.tap("Blue")
		card.tap("Tests")
		card.tap("Lint")
		marks = card.run("""choices().map((node) => {
			const mark = node.querySelector(".mark");
			if (!mark) return [label(node)];
			if (getComputedStyle(mark).visibility === "hidden") return [label(node), "hidden", node.firstElementChild === mark];
			const style = getComputedStyle(mark);
			const filled = style.backgroundColor !== "rgba(0, 0, 0, 0)";
			const ticked = getComputedStyle(mark, "::after").content !== "none";
			const first = node.firstElementChild === mark;
			return [label(node), style.borderRadius === "50%" ? "round" : "square", filled, ticked, first];
		})""")
		offsets = card.run("""(() => {
			const box = (node) => node.getBoundingClientRect();
			const middle = (node) => box(node).y + box(node).height / 2;
			const marked = choices().filter((node) => node.querySelector(".mark") && !node.matches(".talk"));
			const centred = marked.map((row) => middle(row.querySelector(".mark")) - middle(row));
			const column = box(marked[0].querySelector(".mark")).x;
			const labels = box(marked[0].querySelector(".body")).x;
			const texts = [...document.querySelectorAll(".ask .option .body")].map((body) => box(body).x - labels);
			return [...centred, ...marked.map((row) => box(row.querySelector(".mark")).x - column), ...texts].map(Math.abs);
		})()""")
	assert max(offsets) <= 1, offsets
	assert marks == [
		["Red", "round", False, False, True], ["Blue", "round", True, False, True], ["...", "round", False, False, True],
		["Tests", "square", True, True, True], ["Lint", "square", True, True, True], ["...", "square", False, False, True],
		["Chat about this", "hidden", True], ["Send"],
	]


def test_a_render_of_the_thread_keeps_what_is_picked_typed_and_focused(chrome: Gestures) -> None:
	with gestures_on_the_card(chrome, [COLOR], touch=True) as card:
		card.tap("...")
		card.type("Dar")
		card.rerender()
		card.type("k")
		state = card.state()
	assert (state["picked"], state["typed"], state["focused"]) == (["..."], ["Dark"], True)


def heard(thread: Gestures, mark: int = 0) -> JsonDict:
	""" The marks of the thread, and of the `mark`th one's bubble the texts and the labels of the versions it shows. """
	return thread.run(f"""(() => {{
		const bubble = document.querySelectorAll(".heard-mark")[{mark}].closest(".msg");
		const shown = (node) => node.offsetParent !== null;
		return {{
			marks: document.querySelectorAll(".heard-mark").length,
			said: [...bubble.querySelectorAll(".fold, .heard > :last-child")].filter(shown).map((node) => node.innerText),
			versions: [...bubble.querySelectorAll(".version")].filter(shown).map((node) => node.innerText),
			errors: window.__errors,
		}};
	}})()""")


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
def test_the_corrected_mark_puts_what_whisper_heard_in_the_bubble_under_the_mouse_and_a_press_shows_both_versions(
	chrome: Gestures, touch: bool,
) -> None:
	""" The mouse over the mark puts what Whisper heard in place of the text, until it leaves, and a finger never does.
	A click or a tap shows both versions, labelled, until the next one, and the mouse then changes nothing.
	Of the three prompts only the corrected one has a mark, and the thread does not overflow a page 320 pixels wide. """
	mark = 'document.querySelector(".heard-mark")'
	corrected, misheard = "Restart the Kubernetes pods.", "Restart the Cooper Netties pods."
	both: JsonDict = {"marks": 1, "said": [misheard, corrected], "versions": ["HEARD", "CORRECTED"], "errors": []}
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".heard-mark", touch) as thread:
		thread.call("Emulation.setDeviceMetricsOverride", {"width": 320, "height": 844, "deviceScaleFactor": 1, "mobile": touch})
		thread.frames()
		if touch:
			x, y = thread.middle(mark)
			thread.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
			assert heard(thread)["said"] == [corrected]
			thread.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
			thread.frames()
		else:
			thread.hover(mark)
			assert heard(thread) == {"marks": 1, "said": [misheard], "versions": [], "errors": []}
			thread.hover(None)
			assert heard(thread)["said"] == [corrected]
			thread.press(mark)
		assert heard(thread) == both
		wider = '[...document.querySelectorAll("#thread *")].some((node) => node.getBoundingClientRect().right > innerWidth + 1)'
		assert not thread.run(wider)
		if not touch:
			thread.hover(None)
			thread.hover(mark)
			assert heard(thread) == both
		thread.press(mark)
		thread.hover(None)
		assert heard(thread) == {"marks": 1, "said": [corrected], "versions": [], "errors": []}


def test_the_mark_stays_under_the_mouse_when_what_whisper_heard_is_longer_or_shorter(chrome: Gestures) -> None:
	short = "Fix it."
	long = "Open the report of the night, read what failed in the tests of the hub, and tell me which broke again since Monday."
	events: list[JsonDict] = [
		{"id": i, "kind": "prompt", "text": (short, long)[i % 4 // 2], "heard": (long, short)[i % 4 // 2], "at": i} if i % 2
		else {"id": i, "kind": "reply", "text": "Done.", "at": i}
		for i in range(1, 16)
	]
	with driven(chrome, events, ".heard-mark", touch=False) as thread:
		for mark, block, said in ((4, "center", long), (7, "end", short)):
			node = f'document.querySelectorAll(".heard-mark")[{mark}]'
			thread.run(f'{node}.scrollIntoView({{ block: "{block}" }})')
			before = thread.middle(node)
			thread.hover(node)
			assert (heard(thread, mark)["said"], thread.middle(node)) == ([said], before)
			thread.hover(None)


def test_a_reload_without_the_hub_shows_the_shell_from_the_cache_with_its_scripts_running(chrome: Gestures) -> None:
	""" 127.0.0.1 is a secure origin for a browser, so the service worker registers on this plain HTTP server. """
	server = serve({"/api/conversations/c1/events": []}, QUESTIONS_MOCK, worker=True)
	with opened(chrome, server) as page:
		url = f"http://127.0.0.1:{server.server_port}/"
		page.call("Page.navigate", {"url": url})
		installed = "navigator.serviceWorker.ready.then((worker) => Boolean(worker.active))"
		eventually(lambda: page.run(installed), "the service worker to install")

		# Controlled by the worker, this load is kept too, the mock script of the socket included
		page.call("Page.navigate", {"url": url})
		eventually(lambda: page.run("Boolean(navigator.serviceWorker.controller)"), "the worker to control the page")
		eventually(lambda: page.run("caches.match('/mock.js').then(Boolean)"), "the worker to keep the scripts")

		server.shutdown()
		server.server_close()
		page.call("Page.navigate", {"url": url})
		eventually(lambda: page.run("document.body?.textContent.includes('Missions') ?? false"), "the shell to run from the cache")
		assert page.run("window.__errors") == []


def test_a_page_whose_hub_speaks_another_version_reloads_once_the_message_box_is_empty(chrome: Gestures) -> None:
	server = serve({"/api/conversations/c1/events": []}, QUESTIONS_MOCK)
	with opened(chrome, server) as page:
		page.call("Page.navigate", {"url": f"http://127.0.0.1:{server.server_port}/?outdated"})
		eventually(lambda: page.run("Number(localStorage.getItem('loads')) === 2 && window.__greeted"), "the page to reload")
		assert page.run("window.__errors") == []


def test_a_page_whose_hub_speaks_another_version_keeps_the_draft_until_it_is_sent(chrome: Gestures) -> None:
	server = serve({"/api/conversations/c1/events": []}, QUESTIONS_MOCK)
	with opened(chrome, server) as page:
		page.call("Page.navigate", {"url": f"http://127.0.0.1:{server.server_port}/?outdated-typing"})
		opened_socket = "Boolean(window.__socket) && Boolean(document.getElementById('text'))"
		eventually(lambda: page.run(opened_socket), "the page to open its socket")
		page.run("document.getElementById('text').value = 'Draft'")
		eventually(lambda: page.run("window.__greeted"), "the hub to tell its version")
		time.sleep(1.5)  # Longer than the page waits before it reloads
		assert page.run("Number(localStorage.getItem('loads'))") == 1
		page.run("document.getElementById('composer').requestSubmit()")
		reloaded = "Number(localStorage.getItem('loads')) === 2 && window.__greeted"
		eventually(lambda: page.run(reloaded), "the page to reload once the draft is sent")
		assert page.run("window.__errors") == []

