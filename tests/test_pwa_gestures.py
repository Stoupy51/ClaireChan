""" The cards of questions and the marks of corrected prompts, driven in a headless Chrome with the mouse, a finger and the keys. """
# Imports
import json
import time
from collections.abc import Generator
from contextlib import contextmanager

import pytest
import stouputils as stp
from pwa_pages import CHECKS, COLOR, EVENTS, QUESTIONS_MOCK, Devtools, PageServer, asked, loaded, opened as page_of, serve
from stouputils.typing import JsonDict
from waiting import eventually
from websockets.sync.client import ClientConnection

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
class Gestures(Devtools):
	""" A card of questions in a headless Chrome, driven over its DevTools protocol as a user drives it: a tap of a finger on
	a phone (`touch`) or a click of the mouse, and keys pressed one by one, so that what cancels a touch or a key fails here. """

	def __init__(self, socket: ClientConnection, *, touch: bool) -> None:
		super().__init__(socket)
		self.touch = touch

	def as_phone(self) -> None:
		phone: JsonDict = {"width": 390, "height": 844, "deviceScaleFactor": 3, "mobile": True}
		self.call("Emulation.setDeviceMetricsOverride", phone)
		self.call("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})

	def frames(self) -> None:
		""" Waits for the page to draw twice, which settles what an input or a message of the hub moved. """
		self.run("new Promise((done) => requestAnimationFrame(() => requestAnimationFrame(done)))")

	def tap(self, text: str, place: int = 0, *, on_mark: bool = False) -> None:
		""" Touches the `place`th choice whose label is `text`, the field's being "...", in its middle or on its mark. """
		self.press(f"""(() => {{
			const node = choices().filter((each) => label(each) === {json.dumps(text)})[{place}];
			node.scrollIntoView({{ block: "center" }});
			return {json.dumps(on_mark)} ? node.querySelector(".mark") : node;
		}})()""")

	def middle(self, node: str) -> tuple[float, float]:
		""" The middle of the element the script `node` gives, in the page's pixels. """
		middle = self.run(f"""(() => {{
			const box = ({node}).getBoundingClientRect();
			return [box.x + box.width / 2, box.y + box.height / 2];
		}})()""")
		assert stp.is_generic_instance(middle, list[int | float])
		x, y = middle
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

	def swipe(self, start: tuple[int, int], end: tuple[int, int]) -> None:
		self.drag(start, end)
		self.release()

	def drag(self, start: tuple[int, int], end: tuple[int, int], *, pace: float = 0) -> None:
		""" Moves a finger without lifting it, its five moves dated `pace` seconds apart, 0 for as fast as they are sent. """
		x, y = start
		began = time.time()
		for step in range(6):
			point = {"x": x + (end[0] - x) * step / 5, "y": y + (end[1] - y) * step / 5}
			dated: JsonDict = {"timestamp": began + step * pace} if pace else {}
			self.call("Input.dispatchTouchEvent", {"type": "touchMove" if step else "touchStart", "touchPoints": [point]} | dated)
		self.frames()

	def release(self) -> None:
		self.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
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

	def enter(self, *, code: str = "Enter", shift: bool = False) -> None:
		keys: JsonDict = {"key": "Enter", "code": code, "windowsVirtualKeyCode": 13, "modifiers": 8 if shift else 0}
		self.call("Input.dispatchKeyEvent", {"type": "keyDown", "text": "\r"} | keys)
		self.call("Input.dispatchKeyEvent", {"type": "keyUp"} | keys)
		self.frames()

	def rerender(self) -> None:
		""" A message of the hub that draws the thread again, the card with it. """
		self.run('window.__socket.onmessage({ data: JSON.stringify({ kind: "queue", conversation: "c1", items: [] }) })')
		self.frames()

	def state(self) -> JsonDict:
		""" The labels of the choices picked, the text of each field, whether one has the focus, and what was sent. """
		state = self.run("""({
			picked: [...document.querySelectorAll(".ask .picked")].map(label),
			typed: [...document.querySelectorAll(".ask .own-answer input")].map((field) => field.value),
			focused: document.activeElement?.matches(".ask .own-answer input") ?? false,
			sendable: !document.querySelector(".ask .send")?.disabled,
			verdicts: (window.__sent || []).filter((each) => each.kind === "verdict"),
			errors: window.__errors,
		})""")
		assert stp.is_generic_instance(state, dict[str, object])
		return state


@contextmanager
def gestures_on_the_card(chrome: Devtools, questions: list[JsonDict], *, touch: bool) -> Generator[Gestures]:
	""" The card of a call asking `questions`, in a page that emulates a phone and its touch screen when `touch`. """
	with driven(chrome, [asked(questions)], ".ask .option", touch=touch) as driver:
		yield driver


@contextmanager
def driven(chrome: Devtools, events: list[JsonDict], ready: str, *, touch: bool) -> Generator[Gestures]:
	""" The thread of the conversation c1 whose history is `events`, once it shows `ready`, in a page driven over the
	DevTools protocol, which emulates a phone and its touch screen when `touch`. """
	server = serve({"/api/conversations/c1/events": events}, QUESTIONS_MOCK)
	with opened(chrome, server, touch=touch) as driver:
		loaded(driver, f"http://127.0.0.1:{server.server_port}/")
		eventually(
			lambda: driver.run(f"document.querySelectorAll({json.dumps(ready)}).length && settled()"), f"the thread to show {ready}",
		)
		driver.frames()  # The thread's ResizeObserver scrolls it too, at the next frame
		yield driver


@contextmanager
def opened(chrome: Devtools, server: PageServer, *, touch: bool = False) -> Generator[Gestures]:
	""" A blank page of the `chrome`, driven as a phone and its touch screen when `touch`, else a PC. """
	with page_of(chrome, server, lambda socket: Gestures(socket, touch=touch)) as driver:
		if touch:
			driver.as_phone()
		yield driver


def test_a_single_answer_keeps_one_choice_picked_the_field_included(chrome: Devtools) -> None:
	with gestures_on_the_card(chrome, [COLOR], touch=True) as card:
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


def test_enter_in_the_field_sends_what_the_keyboard_typed(chrome: Devtools) -> None:
	with gestures_on_the_card(chrome, [COLOR], touch=False) as card:
		card.tap("Red")
		card.tap("...")
		card.type("Gold")
		card.enter()
		state = card.state()
	assert state["verdicts"][0]["answers"] == {"Which color?": "Gold"}


def test_several_answers_add_the_field_and_chat_about_this_unpicks_them(chrome: Devtools) -> None:
	with gestures_on_the_card(chrome, [CHECKS], touch=True) as card:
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


def test_each_answer_wears_a_round_mark_for_one_answer_and_a_square_one_for_several(chrome: Devtools) -> None:
	""" The mark opens the row in a column of its own, in the middle of the row, description included.
	Chat about this hides its mark, so that its label lines up with the labels of the answers. """
	with gestures_on_the_card(chrome, [COLOR, CHECKS], touch=True) as card:
		card.tap("Blue")
		card.tap("Tests")
		card.tap("Lint")
		# A row pressed shrinks, and grows back for a moment
		still = "!document.querySelector(':active') && !document.getAnimations().some((each) => each instanceof CSSTransition)"
		eventually(lambda: card.run(still), "the rows to be still")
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
	assert stp.is_generic_instance(offsets, list[int | float])
	assert max(offsets) <= 1, offsets
	assert marks == [
		["Red", "round", False, False, True], ["Blue", "round", True, False, True], ["...", "round", False, False, True],
		["Tests", "square", True, True, True], ["Lint", "square", True, True, True], ["...", "square", False, False, True],
		["Chat about this", "hidden", True], ["Send"],
	]


def test_a_render_of_the_thread_keeps_what_is_picked_typed_and_focused(chrome: Devtools) -> None:
	with gestures_on_the_card(chrome, [COLOR], touch=True) as card:
		card.tap("...")
		card.type("Dar")
		card.rerender()
		card.type("k")
		state = card.state()
	assert (state["picked"], state["typed"], state["focused"]) == (["..."], ["Dark"], True)


def heard(thread: Gestures, mark: int = 0) -> JsonDict:
	""" The marks of the thread, and of the `mark`th one's bubble the texts and the labels of the versions it shows. """
	found = thread.run(f"""(() => {{
		const bubble = document.querySelectorAll(".heard-mark")[{mark}].closest(".msg");
		const shown = (node) => node.offsetParent !== null;
		return {{
			marks: document.querySelectorAll(".heard-mark").length,
			said: [...bubble.querySelectorAll(".fold, .heard > :last-child")].filter(shown).map((node) => node.innerText),
			versions: [...bubble.querySelectorAll(".version")].filter(shown).map((node) => node.innerText),
			errors: window.__errors,
		}};
	}})()""")
	assert stp.is_generic_instance(found, dict[str, object])
	return found


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
def test_the_corrected_mark_puts_what_whisper_heard_in_the_bubble_under_the_mouse_and_a_press_shows_both_versions(
	chrome: Devtools, *, touch: bool,
) -> None:
	""" The mouse over the mark puts what Whisper heard in place of the text, until it leaves, and a finger never does.
	A click or a tap shows both versions, labelled, until the next one, and the mouse then changes nothing.
	Of the three prompts only the corrected one has a mark, and the thread does not overflow a page 320 pixels wide. """
	mark = 'document.querySelector(".heard-mark")'
	corrected, misheard = "Restart the Kubernetes pods.", "Restart the Cooper Netties pods."
	both: JsonDict = {"marks": 1, "said": [misheard, corrected], "versions": ["HEARD", "CORRECTED"], "errors": []}
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".heard-mark", touch=touch) as thread:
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


def test_the_mark_stays_under_the_mouse_when_what_whisper_heard_is_longer_or_shorter(chrome: Devtools) -> None:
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


def test_swiping_the_thread_opens_and_closes_one_panel_at_a_time(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".hers", touch=True) as phone:
		panels = "document.querySelectorAll('#drawer.open, #context:not([hidden])').length"
		phone.swipe((100, 350), (260, 360))
		eventually(lambda: phone.run("document.getElementById('drawer').getBoundingClientRect().x === 0"), "menu open")
		assert phone.run("document.getElementById('scrim').classList.contains('open')")
		phone.swipe((275, 420), (90, 420))
		eventually(lambda: phone.run("document.getElementById('drawer').getBoundingClientRect().right <= 0"), "menu closed")
		assert phone.run(panels) == 0
		phone.swipe((275, 420), (90, 420))
		assert phone.run("!document.getElementById('context').hidden")
		phone.swipe((100, 350), (260, 360))
		assert phone.run(panels) == 0


def test_the_menu_and_the_context_panel_follow_the_finger_and_stay_where_it_left_them_past_halfway(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".hers", touch=True) as phone:
		for panel, start, short, far, hidden in (
			("drawer", (50, 350), (150, 350), (290, 350), "box.right <= 0"),
			("context", (340, 420), (240, 420), (80, 420), "box.width === 0"),
		):
			box = f"(() => {{ const box = document.getElementById('{panel}').getBoundingClientRect(); return %s; }})()"
			partly = box % "box.width > 0 && box.right > 0 && box.x < innerWidth && (box.x < 0 || box.right > innerWidth)"
			whole = box % "box.width > 0 && box.x >= 0 && box.right <= innerWidth"
			phone.drag(start, short, pace=0.1)  # 20 px every 100 ms is no flick
			assert phone.run(partly), f"the {panel} to follow the finger"
			phone.release()
			eventually(lambda box=box, hidden=hidden: phone.run(box % hidden), f"the {panel} back after a short drag")
			phone.drag(start, far, pace=0.1)
			phone.release()
			eventually(lambda whole=whole: phone.run(whole), f"the {panel} open after a long drag")
			phone.drag(far, start, pace=0.1)
			assert phone.run(partly), f"the {panel} to follow the finger back"
			phone.release()
			eventually(lambda box=box, hidden=hidden: phone.run(box % hidden), f"the {panel} closed")


def test_short_and_diagonal_moves_and_scrolling_code_leave_the_thread_open(chrome: Devtools) -> None:
	events = [{"id": 1, "kind": "reply", "text": "```\n" + "word " * 80 + "\n```", "at": 1}]
	with driven(chrome, events, "pre", touch=True) as phone:
		phone.swipe((100, 340), (130, 340))
		phone.swipe((100, 340), (170, 520))
		_, y = phone.middle("document.querySelector('pre')")
		phone.swipe((290, int(y)), (90, int(y)))
		assert phone.run("document.querySelector('pre').scrollLeft > 0")
		assert phone.run("!document.querySelector('#drawer.open, #context:not([hidden])')")


@pytest.mark.parametrize("page", ["settings", "consumption", "maps"])
def test_swiping_right_goes_back_to_the_thread_from_a_menu_page(chrome: Devtools, page: str) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".hers", touch=True) as phone:
		phone.press("document.getElementById('menu')")
		eventually(lambda: phone.run("document.getElementById('drawer').getBoundingClientRect().x === 0"), "menu open")
		phone.press(f"document.getElementById('open-{page}')")
		assert phone.run(f"!document.getElementById('{page}').hidden")
		phone.swipe((70, 400), (275, 400))
		assert phone.run("!document.querySelector('main').hidden && !document.querySelector('#drawer.open')")


def test_the_mouse_wheel_scrolls_settings_in_both_margins(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 1600, "height": 480, "deviceScaleFactor": 1, "mobile": False})
		page.press('document.querySelector("[data-view=settings]")')
		wheel: JsonDict = {"type": "mouseWheel", "y": 200, "deltaX": 0}
		top = 'document.querySelector("#settings .page-body").scrollTop'
		page.call("Input.dispatchMouseEvent", wheel | {"x": 400, "deltaY": 120})
		eventually(lambda: page.run(f"{top} > 0"), "the left margin to scroll down")
		page.call("Input.dispatchMouseEvent", wheel | {"x": 1450, "deltaY": -120})
		eventually(lambda: page.run(f"{top} === 0"), "the right margin to scroll up")


def tell(page: Gestures, message: JsonDict) -> None:
	""" Delivers `message` to the page as the hub's socket would. """
	page.run(f"window.__socket.onmessage({{ data: JSON.stringify({json.dumps(message)}) }})")
	page.frames()


CONTEXT: JsonDict = {
	"kind": "context", "conversation": "c1", "model": "claude-opus-5-5", "used": 120_000, "window": 1_000_000, "added": 0,
	"estimated": False, "mcp_tools": [], "agents": [], "mcp_deferred": [],
	"categories": [{"id": "messages", "name": "Messages", "tokens": 120_000, "kind": "used"}],
}


def test_delete_with_browser_dialogs_blocked(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		page.run("window.confirm = () => false; window.prompt = () => null; true")
		page.press("document.querySelector('#rename')")
		page.type("Test")
		page.enter()
		assert page.run("window.__sent.find(item => item.kind === 'rename')?.title") == "Test"
		page.press("document.querySelector('#delete')")
		assert page.run("!!document.querySelector('dialog[open]')")
		page.press("document.querySelector('dialog[open] input[type=checkbox]')")
		page.press("document.querySelector('dialog[open] button[type=button]')")
		assert not page.run("window.__sent.some(item => item.kind === 'delete')")
		page.press("document.querySelector('#delete')")
		page.press("document.querySelector('dialog[open] button[type=submit]')")
		assert page.run("window.__sent.filter(item => item.kind === 'delete')") == [{"kind": "delete", "conversation": "c1"}]


def test_the_context_panel_never_keeps_the_last_conversation_once_a_new_one_starts(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 1600, "height": 900, "deviceScaleFactor": 1, "mobile": False})
		tell(page, CONTEXT)
		page.press("document.querySelector('#toggle-context')")
		eventually(lambda: page.run("!!document.querySelector('#context-body .context-total')"), "the context of c1")
		page.press("document.querySelector('#new')")
		page.press("document.querySelector('#text')")
		page.type("Cartes")
		page.press("document.querySelector('#send')")
		tell(page, {"kind": "event", "conversation": "c2", "event": {"id": 1, "kind": "prompt", "text": "Cartes", "at": 1}})
		assert not page.run("!!document.querySelector('#context-body .context-total')")
		assert page.run("window.__sent.findLast((each) => each.kind === 'context').conversation") == "c2"


def test_the_context_panel_sets_the_auto_compact_window_by_a_preset_or_a_number_of_thousands(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 1600, "height": 900, "deviceScaleFactor": 1, "mobile": False})
		tell(page, CONTEXT)
		eventually(lambda: page.run("!!document.querySelector('#context-body select.autocompact')"), "the selector")
		options = page.run("[...document.querySelectorAll('#context-body select.autocompact option')].map((each) => each.textContent)")
		assert options == ["Auto", "1M", "500K", "400K", "300K", "200K"]

		def choose(value: str) -> None:
			page.run(f"""(() => {{
				const field = document.querySelector("#context-body select.autocompact");
				field.value = {json.dumps(value)};
				field.dispatchEvent(new Event("change"));
			}})()""")

		def number(value: str) -> None:
			page.run(f"""(() => {{
				const field = document.querySelector("#context-body input.autocompact");
				field.value = {json.dumps(value)};
				field.dispatchEvent(new Event("change"));
			}})()""")

		def sent() -> list[int]:
			messages = page.run("window.__sent.filter((each) => each.kind === 'model').map((each) => each.autocompact)")
			assert stp.is_generic_instance(messages, list[int])
			return messages

		choose("300000")
		eventually(lambda: sent() == [300_000], "the preset to be sent")
		number("50")
		number("250")
		eventually(lambda: sent() == [300_000, 250_000], "the number of thousands to be sent, 50 being too small")
		assert page.run("window.__errors") == []


def test_delete_confirmation_can_be_restored_in_settings(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 1600, "height": 900, "deviceScaleFactor": 1, "mobile": False})
		page.frames()
		delete = "document.querySelector('#delete')"
		page.press(delete)
		assert page.run("getComputedStyle(document.querySelector('dialog[open]'), '::backdrop').backdropFilter") == "blur(1px)"
		page.press("document.querySelector('dialog[open] input[type=checkbox]')")
		page.press("document.querySelector('dialog[open] button[type=submit]')")
		page.press(delete)
		assert page.run("window.__sent.filter(item => item.kind === 'delete').length") == 2
		page.press("document.querySelector('[data-view=settings]')")
		page.run("document.querySelector('#confirm-delete').scrollIntoView({block:'center'})")
		page.press("document.querySelector('#confirm-delete')")
		page.press("document.querySelector('#close-settings')")
		page.press(delete)
		assert page.run("!!document.querySelector('dialog[open]')")
		assert page.run("window.__sent.filter(item => item.kind === 'delete').length") == 2


def test_the_header_shows_the_running_model_even_outside_the_catalog(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		tell(page, CONTEXT | {"model": "gpt-6.3-astra"})
		button = "document.querySelector('#where .model-button')"
		eventually(lambda: page.run(f"{button}.title === 'gpt-6.3-astra'"), "the model reported by Codex")
		assert "GPT-6.3 Astra" in str(page.run(f"{button}.textContent"))


def test_a_waiting_prompt_is_sent_at_once_by_its_button(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		waiting = {"id": 1, "text": "Vite", "images": 0, "held": False}
		tell(page, {"kind": "queue", "conversation": "c1", "items": [waiting], "late": False})
		button = "[...document.querySelectorAll('.msg.queued button')].find((each) => each.textContent === 'Send now')"
		eventually(lambda: page.run(f"!!{button}"), "the button on the waiting prompt")
		page.press(button)
		sent = "window.__sent.filter((each) => each.kind === 'send_now').map((each) => each.conversation).join()"
		eventually(lambda: page.run(sent) == "c1", "the order to send it now")


def test_a_sister_session_takes_another_auto_compact_window_once_its_restart_is_confirmed(chrome: Devtools) -> None:
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".msg", touch=False) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": 1600, "height": 900, "deviceScaleFactor": 1, "mobile": False})
		tell(page, {
			"kind": "conversation", "id": "child-1", "title": "Reve", "runner": "pc", "child": "running", "updated": 3, "cwd": "",
			"session": "s2", "account": "",
		})
		eventually(lambda: page.run("!!document.querySelector('.item.child')"), "the sister session in the list")
		page.press("document.querySelector('.item.child')")
		tell(page, CONTEXT | {"conversation": "child-1", "window": 400_000})
		selector = "document.querySelector('#context-body select.autocompact')"
		eventually(lambda: page.run(f"!!{selector}"), "the selector")
		assert page.run(f"[{selector}.value, [...{selector}.options].some((each) => each.value === '0')]") == ["400000", False]

		field = "document.querySelector('#context-body input.autocompact')"
		page.run(f"(() => {{ const field = {field}; field.value = '700'; field.dispatchEvent(new Event('change')); }})()")
		eventually(lambda: page.run("!!document.querySelector('dialog[open]')"), "the confirmation of the restart")
		assert not page.run("window.__sent.some((each) => each.kind === 'model')")
		page.press("document.querySelector('dialog[open] button[type=submit]')")
		sent = "window.__sent.filter((each) => each.kind === 'model').map((each) => [each.conversation, each.autocompact])"
		eventually(lambda: page.run(sent) == [["child-1", 700_000]], "the window to be sent")


def test_a_reload_without_the_hub_shows_the_shell_from_the_cache_with_its_scripts_running(chrome: Devtools) -> None:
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


def test_a_page_whose_hub_speaks_another_version_reloads_once_the_message_box_is_empty(chrome: Devtools) -> None:
	server = serve({"/api/conversations/c1/events": []}, QUESTIONS_MOCK)
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?outdated")
		eventually(lambda: page.run("Number(localStorage.getItem('loads')) === 2 && window.__greeted"), "the page to reload")
		assert page.run("window.__errors") == []


def test_a_page_whose_hub_speaks_another_version_keeps_the_draft_until_it_is_sent(chrome: Devtools) -> None:
	server = serve({"/api/conversations/c1/events": []}, QUESTIONS_MOCK)
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?outdated-typing")
		page.run("document.getElementById('text').value = 'Draft'; window.__greet()")
		page.run("new Promise((done) => setTimeout(done, 600))")  # A timer set after the 500 ms one of a reload fires after it
		assert page.run("Number(localStorage.getItem('loads'))") == 1
		page.run("document.getElementById('composer').requestSubmit()")
		reloaded = "Number(localStorage.getItem('loads')) === 2 && window.__greeted"
		eventually(lambda: page.run(reloaded), "the page to reload once the draft is sent")
		assert page.run("window.__errors") == []


def test_pressing_the_blurred_margin_of_a_dialog_closes_it_but_pressing_the_dialog_does_not(chrome: Devtools) -> None:
	server = serve({"/api/conversations/c1/events": []}, QUESTIONS_MOCK)
	with opened(chrome, server) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/")
		page.run("""import("/static/js/dialog.js").then(({ ask }) => { window.__answer = ask("Sure?"); })""")
		eventually(lambda: page.run("!!document.querySelector('.question-dialog[open]')"), "the dialog to open")
		page.press("document.querySelector('.question-dialog p')")
		assert page.run("!!document.querySelector('.question-dialog[open]')")
		for kind in ("mousePressed", "mouseReleased"):
			page.call("Input.dispatchMouseEvent", {"type": kind, "x": 1, "y": 1, "button": "left", "clickCount": 1})
		eventually(lambda: page.run("!document.querySelector('.question-dialog')"), "the margin to close the dialog")
		assert page.run("window.__answer.then((answer) => answer === null)")

