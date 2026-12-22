""" The editor of the mind maps in a headless Chrome, on a real hub: what a user does on the page is read back from the hub. """
# Imports
import asyncio
import json
import threading
from collections.abc import Generator
from contextlib import closing, contextmanager
from pathlib import Path

import pytest
import stouputils as stp
import uvicorn
from pwa_pages import Devtools, opened, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import Gestures
from waiting import eventually

from clairechan.hub.server import create_app
from clairechan.hub.store import Store
from clairechan.hub.store.maps import Edit, Idea, Link

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
MODIFIERS: dict[str, int] = {"Alt": 1, "Ctrl": 2, "Shift": 8}
CODES: dict[str, int] = {
	"Tab": 9, "Enter": 13, "Escape": 27, " ": 32, "ArrowLeft": 37, "ArrowUp": 38, "ArrowRight": 39, "ArrowDown": 40, "Delete": 46,
}
START: str = """
window.__errors = [];
addEventListener("error", (event) => window.__errors.push(event.message));
addEventListener("unhandledrejection", (event) => window.__errors.push(String(event.reason)));
const first = !localStorage.getItem("claire.token");
if (first) for (const [key, value] of Object.entries(KEPT)) localStorage.setItem(`claire.${key}`, value);
"""
TREE: list[Idea] = [
	Idea(id="root", title="Plan"),
	Idea(id="a", parent="root", title="Alpha", side="right", color="blue"),
	Idea(id="a1", parent="a", title="First"),
	Idea(id="a2", parent="a", title="Second"),
	Idea(id="b", parent="root", title="Beta", side="right", color="pink"),
	Idea(id="b1", parent="b", title="Third"),
]
""" Two branches on the right of the root, the first above the second. """
PLACES: str = "Object.fromEntries([...document.querySelectorAll('.idea')].map((node) => [node.dataset.id, node.style.transform]))"


# Classes
class Editor(Gestures):
	""" A page of a hub at `address`, on its map `id`. """

	address: str = ""
	id: str = ""

	def sized(self, width: int) -> None:
		screen: JsonDict = {"width": width, "height": 720, "deviceScaleFactor": 1, "mobile": False}
		self.call("Emulation.setDeviceMetricsOverride", screen)

	def key(self, keys: str) -> None:
		""" Presses a key or a shortcut, as `Ctrl+Shift+v`. """
		*held, key = keys.split("+")
		pressed: JsonDict = {"key": key, "modifiers": sum(MODIFIERS[each] for each in held)}
		pressed["windowsVirtualKeyCode"] = CODES.get(key, ord(key.upper()[0]))
		self.call("Input.dispatchKeyEvent", {"type": "rawKeyDown"} | pressed)
		self.call("Input.dispatchKeyEvent", {"type": "keyUp"} | pressed)
		self.frames()

	def mouse(self, start: tuple[float, float], end: tuple[float, float], held: str = "") -> None:
		""" Presses the mouse at a point, moves it to another in a few steps, and releases it, a key held. """
		event: JsonDict = {"button": "left", "clickCount": 1, "modifiers": MODIFIERS.get(held, 0)}
		steps = [(start[0] + (end[0] - start[0]) * step / 5, start[1] + (end[1] - start[1]) * step / 5) for step in range(1, 6)]
		self.call("Input.dispatchMouseEvent", event | {"type": "mousePressed", "buttons": 1, "x": start[0], "y": start[1]})
		for x, y in steps if start != end else []:
			self.call("Input.dispatchMouseEvent", event | {"type": "mouseMoved", "buttons": 1, "x": x, "y": y})
		self.call("Input.dispatchMouseEvent", event | {"type": "mouseReleased", "buttons": 0, "x": end[0], "y": end[1]})
		self.frames()

	def click(self, node: str, held: str = "") -> None:
		self.settle()
		middle = self.middle(node)
		self.mouse(middle, middle, held)

	def settle(self) -> None:
		""" Waits for the view of the board to end its glide. """
		self.run("""new Promise((done) => {
			let [last, still] = ["", 0];
			const look = () => {
				const now = document.getElementById("sheet").style.transform;
				still = now === last ? still + 1 : 0;
				last = now;
				if (still > 3) done();
				else requestAnimationFrame(look);
			};
			look();
		})""")

	def tool(self, act: str) -> None:
		""" Presses a button of the toolbar, or a line of its menu. """
		self.settle()
		button = f"document.querySelector('#map-tools [data-act={act}]')"
		if self.run(f"!{button}"):
			self.tool("more")
			button = f"document.querySelector('#map-more-menu [data-act={act}]')"
		self.run(f"{button}.scrollIntoView({{ inline: 'nearest', block: 'nearest' }})")
		self.press(button)

	def view(self, name: str) -> None:
		""" Picks a line of the menu of the map's views. """
		self.press("document.getElementById('map-view')")
		self.press(f"document.querySelector('#map-view-menu [data-view={name}]')")

	def picked(self) -> list[str]:
		found = self.run("[...document.querySelectorAll('.idea.selected')].map((node) => node.dataset.id).sort()")
		assert stp.is_generic_instance(found, list[str])
		return found

	def ideas(self) -> dict[str, JsonDict]:
		""" The ideas of the map as the hub has them. """
		text = self.run(f"""fetch("/api/maps/{self.id}?check", {{
			headers: {{ Authorization: `Bearer ${{localStorage.getItem("claire.token")}}` }},
		}}).then((answer) => answer.text())""")
		return {idea["id"]: idea for idea in json.loads(str(text))["ideas"]}

	def has(self, id: str, **fields: object) -> None:
		""" Waits for the hub to have an idea with these values. """
		eventually(lambda: fields.items() <= self.ideas().get(id, {}).items(), f"{id} to have {fields} among {self.ideas()}")

	def changed_elsewhere(self, *changes: JsonDict) -> None:
		""" Changes the map as another device does, which the hub then tells the page. """
		body = json.dumps({"batch": "other", "changes": changes})
		self.run(f"""fetch("/api/maps/{self.id}/changes", {{
			method: "POST",
			headers: {{ Authorization: `Bearer ${{localStorage.getItem("claire.token")}}`, "Content-Type": "application/json" }},
			body: JSON.stringify({body}),
		}})""")

	def reload(self) -> None:
		""" Loads the page, and goes to the maps, which open on the last one shown. """
		self.call("Page.navigate", {"url": self.address})
		wired = "document.readyState === 'complete' && !!document.querySelector('#open-maps')?.onclick"
		eventually(lambda: self.run(wired), "the page")
		self.run("document.getElementById('open-maps').click()")
		eventually(lambda: self.run("!!document.querySelector('.idea')"), "the map")
		self.settle()


# Functions
def idea(id: str) -> str:
	return f"document.querySelector('.idea[data-id={id}]')"


@contextmanager
def editing(chrome: Devtools, folder: Path, ideas: list[Idea], *, touch: bool = False) -> Generator[Editor]:
	""" A map of `ideas`, open in a page of a hub of its own, which must end without an error. """
	store = Store(folder / "hub.db")
	map_id = store.create_map(ideas).id
	server = uvicorn.Server(uvicorn.Config(create_app(store, ["127.0.0.0/8"]), host="127.0.0.1", port=0, log_level="warning"))
	# The loop of the hub's Linux server: Windows' own one sometimes never finishes closing a socket the page holds
	running = threading.Thread(target=asyncio.run, args=(server.serve(),), kwargs={"loop_factory": asyncio.SelectorEventLoop})
	running.start()
	try:
		eventually(lambda: server.started, "the hub to listen")
		with opened(chrome, serve({}, ""), lambda socket: Editor(socket, touch=touch)) as page:
			page.id, page.address = map_id, f"http://127.0.0.1:{server.servers[0].sockets[0].getsockname()[1]}/"
			if touch:
				page.as_phone()
			else:
				page.sized(1280)
			kept = {"token": store.pair("Chrome", "client"), "lang": "en", "map": map_id}
			for domain in ("Page", "Network"):
				page.call(f"{domain}.enable")
			page.call("Page.addScriptToEvaluateOnNewDocument", {"source": START.replace("KEPT", json.dumps(kept))})
			page.reload()
			yield page
			assert page.run("window.__errors") == []
	finally:
		server.should_exit = True
		running.join()


def test_ideas_without_a_title_are_placed_like_the_others(chrome: Devtools, tmp_path: Path) -> None:
	# The hub leaves an empty title out of what it sends, in the map it serves and in a change of another device
	places = "new Set([...document.querySelectorAll('.idea')].map((node) => node.style.transform)).size"
	with editing(chrome, tmp_path, [*TREE, Idea(id="empty", parent="a")]) as page:
		assert page.run(places) == len(TREE) + 1

		page.changed_elsewhere({"op": "add", "idea": {"id": "late", "parent": "b"}})
		eventually(lambda: page.run(places) == len(TREE) + 2, "the idea of the other device to be placed")


def test_ideas_added_while_the_maps_are_away_are_placed_as_on_a_fresh_load(chrome: Devtools, tmp_path: Path) -> None:
	with editing(chrome, tmp_path, TREE) as page:
		page.run("""document.querySelector('#views [data-view=""]').click()""")
		branch: list[JsonDict] = [{"id": "c", "parent": "root", "title": "Gamma"}, {"id": "c1", "parent": "c", "title": "Fourth"}]
		page.changed_elsewhere(*({"op": "add", "idea": each} for each in branch))
		eventually(lambda: page.run("!!document.querySelector('.idea[data-id=c1]')"), "the ideas of the other device")
		page.run("document.getElementById('open-maps').click()")
		page.settle()
		returned = page.run(PLACES)

		page.reload()
		assert returned == page.run(PLACES)


def test_an_idea_with_a_picture_keeps_its_room_when_changed(chrome: Devtools, tmp_path: Path) -> None:
	tall = "data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg' width='60' height='150'/>"
	loaded = "document.querySelector('.idea-image')?.naturalHeight > 0"
	with editing(chrome, tmp_path, [*TREE[:2], Idea(id="a1", parent="a", title="First", image=tall), *TREE[3:]]) as page:
		eventually(lambda: page.run(loaded), "the picture")
		page.settle()

		page.changed_elsewhere({"op": "edit", "id": "a1", "note": "Noted"})
		eventually(lambda: page.run("!!document.querySelector('.idea-note')"), "the change of the other device")
		eventually(lambda: page.run(loaded), "the picture again")
		page.settle()
		changed = page.run(PLACES)

		page.reload()
		eventually(lambda: page.run(loaded), "the picture")
		page.settle()
		assert changed == page.run(PLACES)


def test_several_ideas_are_picked_with_shift_ctrl_and_a_rectangle_then_changed_as_one(chrome: Devtools, tmp_path: Path) -> None:
	with editing(chrome, tmp_path, TREE) as page:
		page.click(idea("a1"))
		page.click(idea("b1"), "Ctrl")
		page.click(idea("a2"), "Shift")
		page.click(idea("b1"), "Ctrl")
		assert page.picked() == ["a1", "a2"]

		page.key("Ctrl+Enter")
		page.has("a1", task="todo")
		page.has("a2", task="todo")
		page.key("Ctrl+z")
		eventually(lambda: not any("task" in each for each in page.ideas().values()), "one undo to take both back")

		page.key("Ctrl+a")
		assert len(page.picked()) == len(TREE)
		page.key("Escape")

		(left, top), (right, bottom) = page.middle(idea("a1")), page.middle(idea("a2"))
		page.mouse((left + 90, top - 25), (right - 10, bottom + 3), "Shift")
		assert page.picked() == ["a1", "a2"]
		page.key("Delete")
		eventually(lambda: page.ideas().keys() == {"root", "a", "b", "b1"}, "both to go")


def test_the_style_of_an_idea_is_pasted_on_all_the_picked_ones(chrome: Devtools, tmp_path: Path) -> None:
	styled = [*TREE[:4], Idea(id="b", parent="root", title="Beta", side="right", color="pink", shape="rect", boundary="auto"), TREE[5]]
	with editing(chrome, tmp_path, styled) as page:
		page.click(idea("b"))
		page.tool("copyStyle")
		page.click(idea("a1"))
		page.click(idea("a2"), "Ctrl")
		page.key("Ctrl+Shift+v")
		for picked in ("a1", "a2"):
			page.has(picked, color="pink", shape="rect", boundary="auto")
		assert page.run("document.querySelectorAll('.map-frame').length") == 3


def test_changes_made_without_the_hub_survive_the_closed_page_and_go_once_it_is_back(chrome: Devtools, tmp_path: Path) -> None:
	with editing(chrome, tmp_path, TREE) as page:
		page.call("Network.setBlockedURLs", {"urls": ["*/api/maps*"]})
		page.click(idea("a1"))
		page.key("Ctrl+Enter")
		page.key("Enter")
		page.type("Offline")
		page.enter()
		page.key("Escape")

		page.reload()
		shown = "[...document.querySelectorAll('.idea')].map((node) => node.innerText.trim())"
		assert "Offline" in str(page.run(shown)) and page.run(f"!!{idea('a1')}.querySelector('.idea-task')")

		page.call("Network.setBlockedURLs", {"urls": []})
		page.has("a1", task="todo")
		eventually(lambda: [each.get("title") for each in page.ideas().values()].count("Offline") == 1, "the new idea once")
		waiting = "Object.keys(localStorage).some((key) => key.startsWith('claire.map-unsent'))"
		eventually(lambda: not page.run(waiting), "nothing to be left to send")


def test_a_change_the_hub_refuses_is_told_and_the_map_read_again(chrome: Devtools, tmp_path: Path) -> None:
	with editing(chrome, tmp_path, TREE) as page:
		page.call("Network.setBlockedURLs", {"urls": ["*/changes"]})
		page.click(idea("a1"))
		page.key("Ctrl+Enter")
		with closing((store := Store(tmp_path / "hub.db")).db):
			store.change_map(page.id, [Edit(id="a2", title="Changed elsewhere")], "pc")
		page.run("""(() => {
			const key = Object.keys(localStorage).find((each) => each.startsWith("claire.map-unsent"));
			const batch = JSON.parse(localStorage.getItem(key));
			batch.changes = [{ op: "edit", id: "gone", title: "Nowhere" }];
			localStorage.setItem(key, JSON.stringify(batch));
		})()""")
		page.reload()
		page.call("Network.setBlockedURLs", {"urls": []})
		eventually(lambda: "refused" in str(page.run("document.getElementById('map-status').textContent")), "the refusal to be told")
		eventually(lambda: page.run(f"{idea('a2')}.innerText.trim()") == "Changed elsewhere", "the map as the hub has it")
		assert page.run(f"!{idea('a1')}.querySelector('.idea-task')")


def test_two_ideas_are_connected_the_line_labelled_then_deleted(chrome: Devtools, tmp_path: Path) -> None:
	with editing(chrome, tmp_path, TREE) as page:
		page.click(idea("a1"))
		page.tool("connect")
		page.click(idea("b1"))
		page.has("a1", links=[{"to": "b1"}])
		page.run("""(() => {
			const field = document.querySelector("#map-style input");
			field.value = "leads to";
			field.dispatchEvent(new Event("change"));
		})()""")
		page.has("a1", links=[{"to": "b1", "label": "leads to"}])
		assert page.run("document.querySelector('.map-link-label').textContent") == "leads to"

		page.key("Escape")
		page.settle()
		on_line = """(() => {
			const line = document.querySelector(".map-link-touch");
			const { x, y } = line.getPointAtLength(line.getTotalLength() / 4).matrixTransform(line.getScreenCTM());
			return [x, y];
		})()"""
		point = page.run(on_line)
		assert stp.is_generic_instance(point, list[int | float])
		page.mouse((point[0], point[1]), (point[0], point[1]))
		assert page.run("!!document.querySelector('.map-link.selected')")
		page.key("Delete")
		eventually(lambda: "links" not in page.ideas()["a1"], "the connection to go")


def test_a_floating_idea_is_made_moved_and_dropped_into_a_branch(chrome: Devtools, tmp_path: Path) -> None:
	with editing(chrome, tmp_path, TREE) as page:
		x, y = page.middle(idea("root"))
		for count in (1, 2):
			for kind in ("mousePressed", "mouseReleased"):
				click: JsonDict = {"type": kind, "x": x - 150, "y": y - 120, "button": "left", "clickCount": count}
				page.call("Input.dispatchMouseEvent", click)
		eventually(lambda: page.run("!!document.querySelector('.idea-editor')"), "the title to be typed")
		page.type("Loose")
		page.enter()

		loose = eventually(lambda: [each for each in page.ideas().values() if each.get("title") == "Loose"], "the floating idea")[0]
		x, y = loose["at"]
		assert (x, y) == pytest.approx((-150, -120), abs=1)
		page.settle()
		start = page.middle(idea(f'"{loose["id"]}"'))
		page.mouse(start, (start[0] + 40, start[1] - 30))
		page.has(loose["id"], at=[x + 40, y - 30])

		page.settle()
		page.mouse(page.middle(idea(f'"{loose["id"]}"')), page.middle(idea("b1")))
		page.has(loose["id"], parent="b1")
		assert "at" not in page.ideas()[loose["id"]]


def test_the_details_of_an_idea_keep_its_date_its_files_and_its_comments(chrome: Devtools, tmp_path: Path) -> None:
	note = tmp_path / "note.txt"
	note.write_text("kept")
	with editing(chrome, tmp_path, TREE) as page:
		page.click(idea("a1"))
		page.tool("details")
		page.run("""(() => {
			const day = document.getElementById("map-due");
			day.value = "2020-01-02";
			day.dispatchEvent(new Event("input"));
			document.getElementById("map-comment").value = "Looks right";
		})()""")
		field = page.call("Runtime.evaluate", {"expression": "document.getElementById('map-files-add')"})["result"]["objectId"]
		page.call("DOM.setFileInputFiles", {"files": [str(note)], "objectId": field})
		eventually(lambda: page.run("document.querySelectorAll('#map-files .map-detail').length"), "the file to be sent")
		page.press("document.querySelector('#map-note button[value=save]')")

		page.has("a1", task="todo", due="2020-01-02")
		saved = page.ideas()["a1"]
		assert saved["comments"][0]["text"] == "Looks right" and saved["comments"][0]["at"]
		assert (saved["files"][0]["name"], saved["files"][0]["size"]) == ("note.txt", 4)
		assert page.run(f"{idea('a1')}.querySelector('[data-due]').dataset.due") == "late"

		page.click(f"{idea('a1')}.querySelector('.idea-task')")
		page.has("a1", task="done")


def test_the_outline_edits_the_map_and_lists_its_tasks_the_next_due_first(chrome: Devtools, tmp_path: Path) -> None:
	tasks = [
		Idea(id="b2", parent="b", title="Later", task="todo"),
		Idea(id="b3", parent="b", title="Over", task="done", due="2025-01-01"),
		Idea(id="b4", parent="b", title="Soon", task="todo", due="2026-01-02"),
	]
	with editing(chrome, tmp_path, [*TREE, *tasks]) as page:
		page.view("outline")
		rows = "[...document.querySelectorAll('.map-row')].map((row) => row.dataset.id)"
		assert page.run(rows) == ["root", "a", "a1", "a2", "b", "b1", "b2", "b3", "b4"]
		page.press("document.querySelector('.map-row[data-id=a]')")
		page.key("ArrowLeft")
		page.has("a", collapsed=True)
		assert page.run(rows) == ["root", "a", "b", "b1", "b2", "b3", "b4"]
		page.key("Tab")
		page.type("Typed here")
		page.enter()
		eventually(lambda: "Typed here" in [each.get("title") for each in page.ideas().values()], "the row typed to reach the hub")

		page.press("document.querySelector('[data-listing=tasks]')")
		assert page.run(rows) == ["b4", "b2", "b3"]


def test_a_presentation_opens_folded_branches_without_changing_the_map(chrome: Devtools, tmp_path: Path) -> None:
	folded = [*TREE[:4], Idea(id="b", parent="root", title="Beta", side="right", color="pink", collapsed=True), TREE[5]]
	with editing(chrome, tmp_path, folded) as page:
		page.view("present")
		title = "document.getElementById('map-slide-title').textContent"
		assert page.run(title) == "Plan"
		page.key("ArrowRight")
		page.key("ArrowRight")
		assert page.run(title) == "Beta"
		page.settle()
		clear = "[...document.querySelectorAll('.idea:not(.faded)')].map((node) => node.dataset.id).sort()"
		assert page.run(clear) == ["b", "b1"]
		page.key("Escape")
		assert page.run("document.getElementById('map-slides').hidden && !document.querySelector('.faded')")
		assert page.run(f"!{idea('b1')}") and page.ideas()["b"]["collapsed"]


def test_the_theme_lines_and_font_of_a_map_are_shared_and_an_icon_shows_on_its_idea(chrome: Devtools, tmp_path: Path) -> None:
	with editing(chrome, tmp_path, TREE) as page:
		page.view("theme")
		page.press("document.querySelector('.theme[data-theme=night]')")
		page.press("document.querySelector('.shape[data-value=curved]')")
		page.press("document.querySelector('.shape[data-value=serif]')")
		page.has("root", theme="night", line="curved", font="serif")
		assert "Georgia" in str(page.run(f"getComputedStyle({idea('a1')}).fontFamily"))

		page.click(idea("a1"))
		page.tool("icons")
		page.press("[...document.querySelectorAll('.icon-grid button')].find((each) => each.textContent === '\\u2b50')")
		page.has("a1", icons="\u2b50")
		assert "\u2b50" in str(page.run(f"{idea('a1')}.innerText"))


def test_a_finger_picks_several_ideas_and_drags_them_together(chrome: Devtools, tmp_path: Path) -> None:
	with editing(chrome, tmp_path, TREE, touch=True) as phone:
		phone.press(idea("a1"))
		phone.tool("several")
		phone.settle()
		phone.press(idea("a2"))
		assert phone.picked() == ["a1", "a2"]
		phone.press("document.getElementById('map-hint-end')")
		phone.settle()

		(x, y), (to_x, to_y) = phone.middle(idea("a1")), phone.middle(idea("b1"))
		phone.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
		eventually(lambda: phone.run("!!document.querySelector('.idea.dragging')"), "the finger to have rested")
		for step in range(1, 6):
			point = {"x": x + (to_x - x) * step / 5, "y": y + (to_y - y) * step / 5}
			phone.call("Input.dispatchTouchEvent", {"type": "touchMove", "touchPoints": [point]})
		phone.release()
		phone.has("a1", parent="b1")
		phone.has("a2", parent="b1")


@pytest.mark.parametrize("touch", [False, True], ids=["mouse", "touch"])
def test_every_control_of_the_map_lies_inside_the_screen(chrome: Devtools, tmp_path: Path, *, touch: bool) -> None:
	linked = [*TREE[:2], Idea(id="a1", parent="a", title="First", links=(Link(to="b1"),)), *TREE[3:]]
	with editing(chrome, tmp_path, linked, touch=touch) as page:
		inside = """(selector) => {
			const { left, top, right, bottom, width } = document.querySelector(selector).getBoundingClientRect();
			return width > 0 && left >= 0 && top >= 0 && right <= innerWidth + 0.5 && bottom <= innerHeight + 0.5;
		}"""
		if not touch:
			page.sized(800)
		page.run("document.getElementById('map-fit').click()")
		page.settle()
		page.press(idea("b1"))
		for act in ("style", "icons"):
			page.tool(act)
			assert page.run(f"({inside})('#map-style') && ({inside})('#map-tools')"), act
		page.tool("more")
		page.settle()
		assert page.run(f"({inside})('#map-more-menu')")
		page.run("document.getElementById('map-more-menu').hidePopover()")
		page.view("theme")
		assert page.run(f"({inside})('#map-style')")
		page.press("document.getElementById('map-view')")
		assert page.run(f"({inside})('#map-view-menu')")

