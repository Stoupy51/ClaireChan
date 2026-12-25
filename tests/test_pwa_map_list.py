""" The list of mind maps of the hub's page, where each map shows drawn small, in a headless Chrome at the size of each device. """
# Imports
import json
import time
from collections.abc import Generator
from contextlib import contextmanager

import pytest
from pwa_pages import EVENTS, QUESTIONS_MOCK, Devtools, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures, opened, tell
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
SCREENS: dict[str, tuple[int, int]] = {"iphone": (390, 844), "ipad": (1180, 820), "pc": (1600, 766)}
IDEAS: list[JsonDict] = [
	{"id": "0", "title": "Plan"},
	{"id": "1", "parent": "0", "title": "Kits", "color": "blue"},
	{"id": "2", "parent": "1", "title": "Bow", "task": "done"},
	{"id": "3", "parent": "1", "title": "Hook", "task": "todo", "due": "2020-01-02"},
	{"id": "4", "parent": "0", "title": "Maps", "color": "pink", "collapsed": True},
	{"id": "5", "parent": "4", "title": "Desert", "task": "todo"},
]
TEXTS: str = "[...document.querySelectorAll('.map-card:first-child svg text')].map((text) => text.textContent).sort()"
READS: str = "performance.getEntriesByType('resource').filter(({ name }) => name.endsWith('/sketch')).length"
FACTS: str = "document.querySelector('.map-facts').innerText"


# Functions
def entry(place: int, **changed: object) -> JsonDict:
	three_hours_ago = time.time() - 3 * 3600 - 60
	return {"id": f"m{place}", "title": f"Map {place}", "revision": 1, "updated": three_hours_ago, "ideas": 6, "deleted": 0} | changed


def hub_of(count: int) -> dict[str, object]:
	""" What a hub of `count` maps answers, which a test changes as the hub would. """
	sketches = {f"/api/maps/m{place}/sketch": {"revision": 1, "ideas": IDEAS} for place in range(count)}
	return {**EVENTS, **sketches, "/api/maps": [entry(place) for place in range(count)]}


def listed(page: Gestures, address: str) -> None:
	""" Loads the page at `address`, then shows its list of maps. """
	loaded(page, address)
	eventually(lambda: page.run("Boolean(window.__greeted)"), "the hub to greet the page")
	page.run("document.getElementById('open-maps').click()")
	eventually(lambda: page.run("!!document.querySelector('.map-card:first-child svg text')"), "the first map to be drawn")


@contextmanager
def map_list(chrome: Devtools, api: dict[str, object], screen: str = "pc") -> Generator[Gestures]:
	server = serve(api, QUESTIONS_MOCK)
	width, height = SCREENS[screen]
	touch = screen != "pc"
	with opened(chrome, server, touch=touch) as page:
		page.call("Emulation.setDeviceMetricsOverride", {"width": width, "height": height, "deviceScaleFactor": 1, "mobile": touch})
		listed(page, f"http://127.0.0.1:{server.server_port}/")
		yield page


@pytest.mark.parametrize("screen", SCREENS)
@pytest.mark.parametrize("count", [1, 6, 40])
def test_the_cards_take_the_width_of_the_page_and_hold_their_drawing(chrome: Devtools, screen: str, count: int) -> None:
	with map_list(chrome, hub_of(count), screen) as page:
		measured: JsonDict = json.loads(str(page.run("""JSON.stringify((() => {
			const box = (node) => node.getBoundingClientRect();
			const cards = [...document.querySelectorAll(".map-card")].map(box);
			const row = cards.filter(({ top }) => top === cards[0].top);
			const list = document.getElementById("maps-cards");
			const sketch = document.querySelector(".map-sketch");
			const inked = [...sketch.querySelectorAll("text, path, rect")].map(box);
			return {
				cards: cards.length, columns: row.length, filled: (row.at(-1).right - row[0].left) / list.clientWidth,
				overflowing: document.documentElement.scrollWidth - innerWidth,
				inside: inked.every(({ left, right, top, bottom }) => left >= box(sketch).left && right <= box(sketch).right
					&& top >= box(sketch).top && bottom <= box(sketch).bottom),
				small: Math.min(...[...sketch.querySelectorAll("text")].map((text) => box(text).height)),
			};
		})())""")))
		assert measured["cards"] == count
		assert measured["columns"] == min(count, {"iphone": 1, "ipad": 2, "pc": 3}[screen])
		assert measured["filled"] > 0.99
		assert measured["overflowing"] <= 0
		assert measured["inside"]
		assert measured["small"] >= 9
		assert page.run("window.__errors") == []


def test_a_card_draws_the_map_as_it_is_folded_and_tells_what_it_holds(chrome: Devtools) -> None:
	with map_list(chrome, hub_of(1)) as page:
		assert page.run(TEXTS) == ["Bow", "Hook", "Kits", "Maps", "Plan"]
		assert "6 ideas, changed 3 hours ago" in str(page.run(FACTS))
		assert "1 of 3 tasks done" in str(page.run(FACTS))
		assert page.run("document.querySelector('.map-tasks .idea-mark').dataset.due") == "late"


def test_a_change_made_on_another_device_shows_on_the_card_at_once(chrome: Devtools) -> None:
	api = hub_of(2)
	with map_list(chrome, api) as page:
		eventually(lambda: page.run("document.querySelectorAll('.map-sketch svg').length === 2"), "both maps to be drawn")
		api["/api/maps/m0/sketch"] = {"revision": 2, "ideas": [IDEAS[0], {"id": "1", "parent": "0", "title": "New"}]}
		tell(page, {"kind": "maps", "maps": [entry(0, revision=2, ideas=2, updated=time.time()), entry(1)]})

		eventually(lambda: page.run(TEXTS) == ["New", "Plan"],"the changed map to be drawn again")
		assert "2 ideas, changed 1 minute ago" in str(page.run(FACTS))
		assert page.run(READS) == 3


def test_a_drawing_is_read_once_its_card_nears_the_screen(chrome: Devtools) -> None:
	with map_list(chrome, hub_of(40), "iphone") as page:
		assert int(str(page.run(READS))) < 5
		page.run("document.querySelector('.map-card:last-child').scrollIntoView()")
		eventually(lambda: page.run("!!document.querySelector('.map-card:last-child svg')"), "the last map to be drawn")
		assert int(str(page.run(READS))) < 12


def test_the_list_shows_its_drawings_without_the_hub(chrome: Devtools) -> None:
	""" A map never drawn on this device says it has no preview, and one the hub changed since keeps the last drawing read. """
	api = hub_of(1)
	with map_list(chrome, api) as page:
		eventually(lambda: page.run("caches.match('/api/maps/m0/sketch').then(Boolean)"), "the drawing to be kept")
		del api["/api/maps/m0/sketch"], api["/api/maps"]
		tell(page, {"kind": "maps", "maps": [entry(0, revision=2), entry(1)]})
		listed(page, str(page.run("location.href")))

		assert page.run(TEXTS) == ["Bow", "Hook", "Kits", "Maps", "Plan"]
		other = "document.querySelector('.map-card:last-child .map-sketch').textContent"
		eventually(lambda: page.run(other) == "No preview without the hub", "the other map to say it has no preview")
		assert page.run("window.__errors") == []

