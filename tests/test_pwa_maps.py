""" The mind maps of the hub's page, driven in a headless Chrome with the mouse and a finger. """
# Imports
from collections.abc import Generator

import pytest
import stouputils as stp
from pwa_pages import EVENTS, QUESTIONS_MOCK, Devtools, launched, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, opened
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser


# Functions
@pytest.fixture(scope="module")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Generator[Devtools]:
	""" The one headless Chrome of the module, driven over the DevTools socket of the browser itself. """
	yield from launched(tmp_path_factory)


def map_opened(page: Gestures, address: str) -> None:
	""" Opens the page at `address`, then its map list, then the first map. """
	loaded(page, address)
	eventually(lambda: page.run("!!document.querySelector('.hers')"), "conversation open")
	page.run("document.getElementById('open-maps').click()")
	eventually(lambda: page.run("!!document.querySelector('.map-open')"), "list of maps")
	page.press("document.querySelector('.map-open')")
	eventually(lambda: page.run("!!document.querySelector('.idea')"), "map open")


def test_swiping_a_map_pans_it_and_only_its_header_opens_history(chrome: Devtools) -> None:
	server = serve({
		**EVENTS,
		"/api/maps/a/history": [{"revision": 0, "at": 1, "changes": 1, "device": "pc"}],
		"/api/maps/a": {"revision": 0, "ideas": [{"id": "root", "title": "Plan"}]},
		"/api/maps": [{"id": "a", "title": "Plan", "ideas": 1, "updated": 1}],
	}, QUESTIONS_MOCK)
	with opened(chrome, server, touch=True) as phone:
		map_opened(phone, f"http://127.0.0.1:{server.server_port}/")
		x, _ = phone.middle("document.querySelector('.idea')")
		phone.swipe((280, 220), (90, 220))
		assert phone.middle("document.querySelector('.idea')")[0] < x
		history = "document.getElementById('map-versions').hidden"
		assert phone.run(history)
		x, y = phone.middle("document.getElementById('map-title')")
		phone.swipe((int(x), int(y)), (20, int(y)))
		eventually(lambda: not phone.run(history), "map history")
		_, y = phone.middle("document.getElementById('map-versions')")
		phone.swipe((150, int(y)), (290, int(y)))
		assert phone.run(history)
		assert phone.run("!document.getElementById('map-area').hidden && !window.__errors.length")


def test_an_idea_keeps_the_width_its_handle_was_dragged_to_and_a_double_click_edits_it(chrome: Devtools) -> None:
	""" The width never exceeds the text, so that the idea keeps its lines once released.
	The board holds the pointer, which a double click must still reach the idea through. """
	title = "Extractor (sorte de pulverizer de cobble, sand, gravel)"
	server = serve({
		**EVENTS,
		"/api/maps/a": {"revision": 0, "ideas": [{"id": "root", "title": "Plan"}, {"id": "x", "parent": "root", "title": title}]},
		"/api/maps": [{"id": "a", "title": "Plan", "ideas": 2, "updated": 1}],
	}, QUESTIONS_MOCK)
	with opened(chrome, server, touch=False) as page:
		map_opened(page, f"http://127.0.0.1:{server.server_port}/")
		idea, handle = 'document.querySelector(".idea[data-id=x]")', 'document.querySelector(".idea[data-id=x] .resize")'
		page.press(idea)

		def lines() -> tuple[int, int]:
			size = page.run(f"[{idea}.offsetWidth, {idea}.offsetHeight]")
			assert stp.is_generic_instance(size, list[int])
			width, height = size
			return width, height

		def drag(by: float) -> tuple[tuple[int, int], tuple[int, int]]:
			""" Drags the handle `by` pixels, and measures the idea before and after the mouse is released. """
			x, y = page.middle(handle)
			mouse: JsonDict = {"button": "left", "buttons": 1, "y": y}
			page.call("Input.dispatchMouseEvent", {"type": "mousePressed", "x": x, "clickCount": 1} | mouse)
			page.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x + by} | mouse)
			during = lines()
			page.call("Input.dispatchMouseEvent", {"type": "mouseReleased", "x": x + by, "clickCount": 1} | mouse | {"buttons": 0})
			page.frames()
			return during, lines()

		narrow = drag(-150)
		assert narrow[0] == narrow[1]
		assert narrow[1][1] > 40
		wide = drag(600)
		assert wide[0][1] == wide[1][1] < narrow[1][1]
		assert wide[0][0] >= wide[1][0] >= narrow[1][0]

		x, y = page.middle(idea)
		for count in (1, 2):
			for kind in ("mousePressed", "mouseReleased"):
				page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": count})
		eventually(lambda: page.run("!!document.querySelector('.idea-editor')"), "the title to be edited")
		assert page.run("window.__errors") == []


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
def test_a_picture_of_an_idea_sits_on_a_light_backing_and_opens_full_size_when_pressed(chrome: Devtools, *, touch: bool) -> None:
	name = "a" * 32 + ".png"
	mock = QUESTIONS_MOCK + """
	const fetchPage = window.fetch;
	window.fetch = (url, options) => String(url).startsWith("/api/images/")
		? fetchPage("/static/icon-192.png") : fetchPage(url, options);
	"""
	ideas = [{"id": "root", "title": "Plan"}, {"id": "x", "parent": "root", "title": "Shot", "image": name}]
	server = serve({
		**EVENTS,
		"/api/maps/a": {"revision": 0, "ideas": ideas},
		"/api/maps": [{"id": "a", "title": "Plan", "ideas": 2, "updated": 1}],
	}, mock)
	with opened(chrome, server, touch=touch) as page:
		map_opened(page, f"http://127.0.0.1:{server.server_port}/")
		eventually(lambda: page.run("document.querySelector('.idea-image')?.naturalWidth"), "the picture to load")
		assert page.run("getComputedStyle(document.querySelector('.idea-image')).backgroundColor") != "rgba(0, 0, 0, 0)"

		page.press("document.querySelector('.idea[data-id=x] .idea-text')")
		assert page.run("!document.querySelector('#viewer[open]')")

		page.press("document.querySelector('.idea-image')")
		shown = "document.querySelector('#viewer[open] #viewer-image')?.src.startsWith('blob:')"
		eventually(lambda: page.run(shown), "the picture to open")
		assert page.run("document.querySelector('#viewer-count').hidden && !window.__errors.length")

