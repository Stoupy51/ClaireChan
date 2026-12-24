""" The interface of the hub's page on a phone: its thread, its drawer, its menus and its mind maps, in a headless Chrome. """
# Imports
import json
import time
from collections.abc import Generator
from contextlib import contextmanager

import pytest
import stouputils as stp
from pwa_pages import EVENTS, QUESTIONS_MOCK, Devtools, launched, loaded, serve
from stouputils.typing import JsonDict
from test_pwa_gestures import CONTEXT as C1_CONTEXT, Gestures, driven, opened, tell
from waiting import eventually

from clairechan.hub.security import SECURITY_HEADERS

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
C1: str = "/api/conversations/c1/events"
LONG: list[JsonDict] = [{"id": i, "kind": "reply", "text": f"Reply {i}. " + "word " * 40, "at": i} for i in range(1, 13)]
""" A thread long enough to scroll on a phone. """
CONTEXT: JsonDict = C1_CONTEXT | {"used": 420_000}
""" What fills the context of c1: 42% of its window. """
AT_END: str = "(({ scrollHeight, scrollTop, clientHeight: h }) => scrollHeight - scrollTop - h < 2)(document.getElementById('thread'))"
""" Whether the thread shows its end. """
CROWDED: str = QUESTIONS_MOCK + """
const session = (id, child) => ({ id, title: id, runner: "pc", account: "", updated: 1, cwd: "", session: "", child });
for (let place = 1; place <= 7; place++) {
	hello.conversations.push(session(`Older ${place}`, ""), session(`Sister ${place}`, "running"));
}
const resets = { five_hour: Date.now() / 1000 + 3600, seven_day: Date.now() / 1000 + 400000 };
const labels = { max: "Claude Max", pro: "Claude Pro", plus: "ChatGPT Plus" };
hello.accounts = { names: Object.keys(labels), preferred: "max", labels, versions: {} };
hello.limits = Object.fromEntries(Object.keys(labels).map((name) => [name, { used: { five_hour: 0.1, seven_day: 0.6 }, resets }]));
// The sisters unfolded and dragged taller by the user, as they stay from a load to the next
localStorage.setItem("claire.children", "1");
localStorage.setItem("claire.childHeight", "235px");
"""
""" A menu full of conversations, sister sessions and accounts. """


# Functions
@pytest.fixture(scope="module")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Generator[Devtools]:
	""" The one headless Chrome of the module, driven over the DevTools socket of the browser itself. """
	yield from launched(tmp_path_factory)


@contextmanager
def hub_page(chrome: Devtools, api: dict[str, object], *, touch: bool = True, mock: str = QUESTIONS_MOCK) -> Generator[Gestures]:
	""" The conversation c1 open in a page whose hub answers `api`, a phone's page when `touch`. """
	server = serve({C1: EVENTS[C1], **api}, mock)
	with opened(chrome, server, touch=touch) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/")
		eventually(lambda: page.run("!!document.querySelector('.msg') && settled()"), "the conversation")
		page.frames()
		yield page


@contextmanager
def with_maps(chrome: Devtools, ideas: list[JsonDict], *, touch: bool) -> Generator[Gestures]:
	""" The conversation c1 open in a page whose hub lists one map of `ideas`. """
	with hub_page(chrome, {
		"/api/maps/a": {"revision": 0, "ideas": ideas},
		"/api/maps": [{"id": "a", "title": "Plan", "ideas": len(ideas), "updated": 1}],
	}, touch=touch) as page:
		yield page


def map_opened(page: Gestures) -> None:
	page.run("document.getElementById('open-maps').click()")
	eventually(lambda: page.run("!!document.querySelector('.map-open')"), "the list of maps")
	page.run("document.querySelector('.map-open').click()")
	eventually(lambda: page.run("!!document.querySelector('.idea')"), "the map")


def event(page: Gestures, **fields: object) -> None:
	""" An event of the conversation c1, as the hub sends one while a turn runs. """
	tell(page, {"kind": "event", "conversation": "c1", "event": dict(fields)})


def command(number: int) -> JsonDict:
	return {"id": number, "kind": "tool", "tool": "Bash", "input": {"command": f"make {number}"}, "use": f"u{number}", "at": number}


def test_an_unfolded_run_of_commands_keeps_the_end_of_the_thread_in_view_as_it_grows(chrome: Devtools) -> None:
	with driven(chrome, [*LONG, *(command(i) for i in range(13, 25))], ".steps summary", touch=True) as phone:
		phone.run("document.querySelector('.steps summary').click()")
		eventually(lambda: phone.run("document.querySelectorAll('.steps li').length === 12"), "the run to unfold")
		phone.run("const thread = document.getElementById('thread'); thread.scrollTop = thread.scrollHeight")
		phone.frames()

		event(phone, **command(25))
		eventually(lambda: phone.run("document.querySelectorAll('.steps li').length === 13"), "the new command")
		phone.frames()
		assert phone.run(AT_END)

		event(phone, id=26, kind="reply", text="Built.", at=26)
		phone.frames()
		assert phone.run(AT_END)

		# A reader up in the thread stays where they are
		phone.run("document.getElementById('thread').scrollTop = 100")
		phone.frames()
		event(phone, id=27, kind="reply", text="Tested.", at=27)
		assert phone.run("document.getElementById('thread').scrollTop") == 100


def pasted(page: Gestures, target: str) -> None:
	""" Pastes a picture where the script `target` gives, as Ctrl+V of a screenshot does. """
	page.run(f"""(async () => {{
		const canvas = new OffscreenCanvas(8, 8);
		canvas.getContext("2d").fillRect(0, 0, 8, 8);
		const data = new DataTransfer();
		data.items.add(new File([await canvas.convertToBlob()], "shot.png", {{ type: "image/png" }}));
		({target}).dispatchEvent(new ClipboardEvent("paste", {{ clipboardData: data, bubbles: true, cancelable: true }}));
	}})()""")


def test_a_picture_pasted_on_a_map_goes_to_its_idea_and_not_to_the_message_being_written(chrome: Devtools) -> None:
	with with_maps(chrome, [{"id": "root", "title": "Plan"}], touch=False) as page:
		page.run("""window.__posted = 0;
			const fetched = window.fetch;
			window.fetch = async (url, init) => {
				const answer = await fetched(url, init);
				if (url === "/api/map-images") window.__posted++;
				return answer;
			};""")
		map_opened(page)

		pasted(page, "document.getElementById('board')")
		eventually(lambda: page.run("window.__posted === 1"), "the picture to reach the idea")
		page.frames()
		assert page.run("document.getElementById('attachments').childElementCount") == 0

		page.run("document.getElementById('map-back').click()")
		page.run("document.getElementById('map-back').click()")
		pasted(page, "document.getElementById('text')")
		eventually(lambda: page.run("document.getElementById('attachments').childElementCount === 1"), "the picture to attach")
		assert json.loads(str(page.run("JSON.stringify(window.__errors)"))) == []


def box(page: Gestures, node: str) -> dict[str, float]:
	""" Where the element the script `node` gives lies on the screen. """
	found = page.run(f"({node}).getBoundingClientRect().toJSON()")
	assert stp.is_generic_instance(found, dict[str, int | float])
	return found


def test_the_copy_button_of_a_reply_sits_under_its_text_on_a_phone(chrome: Devtools) -> None:
	with driven(chrome, LONG, ".hers .copy", touch=True) as phone:
		last = "[...document.querySelectorAll('.hers')].at(-1)"
		assert box(phone, f"{last}.querySelector('.copy')")["y"] >= box(phone, f"{last}.querySelector('p')")["bottom"]


@pytest.mark.parametrize("language", ["en", "fr"])
def test_new_conversation_takes_the_whole_menu_on_a_phone(chrome: Devtools, language: str) -> None:
	mock = QUESTIONS_MOCK + f'localStorage.setItem("claire.lang", "{language}");'
	with hub_page(chrome, {}, mock=mock) as phone:
		phone.press("document.getElementById('menu')")
		eventually(lambda: box(phone, "document.getElementById('drawer')")["x"] == 0, "the menu to open")
		new = box(phone, "document.getElementById('new')")
		assert new["width"] >= box(phone, "document.querySelector('.drawer-actions')")["width"] - 1
		assert phone.run("(({ scrollWidth, clientWidth }) => scrollWidth <= clientWidth)(document.querySelector('#new span'))")
		for button in ("open-maps", "open-consumption", "open-settings"):
			assert box(phone, f"document.getElementById('{button}')")["y"] >= new["bottom"]


@contextmanager
def crowded_menu(chrome: Devtools, language: str) -> Generator[Gestures]:
	""" The menu open on a phone of 414 by 815 px, what its notch and home bar leave of 896 px of height. """
	with hub_page(chrome, {}, mock=CROWDED + f'localStorage.setItem("claire.lang", "{language}");') as phone:
		phone.call("Emulation.setDeviceMetricsOverride", {"width": 414, "height": 815, "deviceScaleFactor": 2, "mobile": True})
		phone.press("document.getElementById('menu')")
		eventually(lambda: box(phone, "document.getElementById('drawer')")["x"] == 0, "the menu to open")
		phone.frames()
		yield phone


@pytest.mark.parametrize("language", ["en", "fr"])
def test_a_crowded_menu_leaves_the_conversations_room_on_a_phone(chrome: Devtools, language: str) -> None:
	with crowded_menu(chrome, language) as phone:
		assert abs(box(phone, "document.getElementById('children')")["height"] - 235) < 2, "the sisters keep their dragged height"
		# Room for the day's title and three conversations of two lines
		assert box(phone, "document.getElementById('list')")["height"] >= 220
		search = box(phone, "document.getElementById('search')")
		for button in ("open-maps", "open-consumption", "open-settings"):
			beside = box(phone, f"document.getElementById('{button}')")
			assert beside["y"] < search["bottom"] and beside["bottom"] > search["y"] and beside["height"] >= 36
		assert phone.run("(({ scrollWidth, clientWidth }) => scrollWidth <= clientWidth)(document.getElementById('drawer'))")


def test_a_button_goes_back_down_the_thread_with_a_dot_once_she_replies(chrome: Devtools) -> None:
	with driven(chrome, LONG, ".hers", touch=True) as phone:
		shown = "(({ offsetParent, classList }) => offsetParent ? [classList.contains('new')] : [])(document.getElementById('jump'))"
		assert phone.run(shown) == []
		phone.run("document.getElementById('thread').scrollTop = 0")
		eventually(lambda: phone.run(shown) == [False], "the button to go back down")
		event(phone, id=13, kind="reply", text="Done.", at=13)
		assert phone.run(shown) == [True]
		phone.press("document.getElementById('jump')")
		eventually(lambda: phone.run(shown) == [], "the button to go")
		assert phone.run(AT_END)


def test_a_clear_is_undone_from_its_thread_until_a_message_follows_it(chrome: Devtools) -> None:
	cleared: JsonDict = {"id": 13, "kind": "cleared", "session": "s1", "at": 13}
	history = [*LONG, cleared]
	button = "!!document.querySelector('.undo-clear')"
	with driven(chrome, history, ".cleared", touch=True) as phone:
		phone.press("document.querySelector('.undo-clear')")
		sent = "window.__sent?.some((each) => each.kind === 'unclear' && each.conversation === 'c1')"
		eventually(lambda: phone.run(sent), "the undo")

		# The hub rewrites the history, which the page reads again
		history.remove(cleared)
		tell(phone, {"kind": "conversation", "id": "c1", "rewritten": True})
		eventually(lambda: not phone.run("!!document.querySelector('.cleared')"), "the line to go")
		assert not phone.run(button)

		event(phone, **cleared)
		assert phone.run(button)
		event(phone, id=14, kind="prompt", text="And the footer?", at=14)
		assert not phone.run(button)


def test_the_context_icon_fills_as_the_context_does_with_the_panel_closed(chrome: Devtools) -> None:
	with driven(chrome, EVENTS[C1], ".hers", touch=True) as phone:
		eventually(lambda: phone.run("window.__sent?.some((each) => each.kind === 'context')"), "the context to be asked")
		filled = "document.querySelector('#toggle-context .gauge-fill').getAttribute('stroke-dasharray')"
		tell(phone, CONTEXT)
		assert phone.run(filled) == "42 100"
		assert "42" in str(phone.run("document.getElementById('toggle-context').title"))
		assert phone.run("document.getElementById('context').hidden")
		tell(phone, {"kind": "usage", "conversation": "c1", "context": 900_000, "heavy": False})
		assert phone.run(filled) == "90 100"
		event(phone, id=9, kind="cleared", at=9)
		assert phone.run(filled) == "0 100"


SENT: list[JsonDict] = [
	{"id": 1, "kind": "prompt", "text": "Build it", "images": ["a.png"], "at": 1},
	{"id": 2, "kind": "reply", "text": "Done.", "at": 2},
]
MENU_OPEN: str = "!!document.querySelector('dialog.sheet[open]')"
""" Whether the menu of a sent message shows. """


def held(page: Gestures, label: str) -> None:
	""" Holds a finger on the message sent until its menu shows, lifts it, and taps the choice `label`. """
	x, y = page.middle("document.querySelector('.msg.mine .fold')")
	page.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
	eventually(lambda: page.run(MENU_OPEN), "the menu of the message")
	page.release()
	assert page.run(MENU_OPEN), "the menu to stay once the finger is lifted"
	page.press(f"[...document.querySelectorAll('dialog.sheet button')].find((row) => row.textContent === '{label}')")
	eventually(lambda: not page.run(MENU_OPEN), "the menu to close")


def test_a_long_press_on_a_sent_message_copies_it_sends_it_again_or_takes_it_back(chrome: Devtools) -> None:
	with driven(chrome, SENT, ".msg.mine", touch=True) as phone:
		phone.run("""navigator.clipboard.writeText = async (text) => { window.__copied = text; };
			const fetched = window.fetch;
			window.fetch = async (url, init) => {
				if (!String(url).startsWith("/api/images/")) return fetched(url, init);
				const canvas = new OffscreenCanvas(8, 8);
				canvas.getContext("2d");
				return new Response(await canvas.convertToBlob());
			};
			document.getElementById("text").value = "unsent";""")
		held(phone, "Copy")
		assert phone.run("window.__copied") == "Build it"

		held(phone, "Send again")
		prompts = "JSON.stringify((window.__sent || []).filter((each) => each.kind === 'prompt'))"
		eventually(lambda: json.loads(str(phone.run(prompts))), "the message to be sent again")
		[sent] = json.loads(str(phone.run(prompts)))
		assert (sent["text"], [image["type"] for image in sent["images"]]) == ("Build it", ["image/jpeg"])
		assert phone.run("document.getElementById('text').value") == "unsent"

		held(phone, "Take back")
		eventually(lambda: phone.run("document.getElementById('attachments').childElementCount === 1"), "the picture back")
		assert phone.run("document.getElementById('text').value") == "unsent\nBuild it"


def test_a_right_click_on_a_sent_message_keeps_the_menu_of_the_browser(chrome: Devtools) -> None:
	with driven(chrome, SENT, ".msg.mine", touch=False) as page:
		x, y = page.middle("document.querySelector('.msg.mine .fold')")
		for kind in ("mousePressed", "mouseReleased"):
			page.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "right", "clickCount": 1})
		page.frames()
		assert not page.run(MENU_OPEN)


@contextmanager
def drawer_of_days(chrome: Devtools) -> Generator[Gestures]:
	""" The menu of a phone open on c1, last moved in 1970, two conversations of today and one of yesterday. """
	with driven(chrome, EVENTS[C1], ".hers", touch=True) as phone:
		now = int(time.time())
		for number, updated in ((2, now), (3, now - 1), (4, now - 86_400)):
			tell(phone, {
				"kind": "conversation", "id": f"c{number}", "title": f"Plan {number}", "runner": "pc", "account": "",
				"updated": updated, "cwd": "", "session": f"s{number}", "child": "",
			})
		phone.press("document.getElementById('menu')")
		eventually(lambda: box(phone, "document.getElementById('drawer')")["x"] == 0, "the menu to open")
		yield phone


def row(number: int) -> str:
	return f"[...document.querySelectorAll('#list .item')].find((item) => item.textContent.includes('Plan {number}'))"


LONG_TITLE: str = "Refaire le site de l'association avant la réunion de rentrée du mois prochain"


def test_a_row_of_the_menu_holds_on_one_line_the_title_giving_way(chrome: Devtools) -> None:
	found: list[JsonDict] = [{"conversation": "c2", "id": 1, "excerpt": "La maquette du site est prête."}]
	with hub_page(chrome, {"/api/search": found}) as phone:
		tell(phone, {
			"kind": "conversation", "id": "c2", "title": LONG_TITLE, "runner": "pc", "account": "",
			"updated": int(time.time()), "cwd": "", "session": "s2", "child": "",
		})
		# The most a row may hold: the assistant's conversation, unread and working
		tell(phone, {"kind": "voice", "conversation": "c2"})
		for number, kind in ((1, "reply"), (2, "prompt")):
			tell(phone, {"kind": "event", "conversation": "c2", "event": {"id": number, "kind": kind, "text": "Go", "at": number}})
		phone.press("document.getElementById('menu')")
		eventually(lambda: box(phone, "document.getElementById('drawer')")["x"] == 0, "the menu to open")

		item = "document.querySelector('#list .item:not(.current)')"
		row_box, label, meta = (box(phone, item + part) for part in ("", ".querySelector('.label')", ".querySelector('.meta')"))
		assert meta["top"] < label["bottom"] and meta["bottom"] > label["top"], "one line"
		assert label["right"] <= meta["left"] and meta["right"] <= row_box["right"]
		assert label["width"] >= 80, "enough of the title to know the conversation"
		assert phone.run(f"(({{ scrollWidth, clientWidth }}) => scrollWidth > clientWidth)({item}.querySelector('.label'))")
		for mark in (".env", ".busy"):
			assert 0 < box(phone, f"{item}.querySelector('{mark}')")["width"] <= 8, f"{mark} is its colour alone"
		assert phone.run(f"{item}.title") == "PC", "the machine, named under the pointer"

		phone.run("""const search = document.getElementById('search');
			search.value = 'maquette';
			search.dispatchEvent(new Event('input'));""")
		excerpt = "document.querySelector('#matches .excerpt')"
		eventually(lambda: phone.run(f"!!{excerpt}"), "the messages found")
		assert box(phone, excerpt)["top"] >= box(phone, f"{excerpt}.parentElement.querySelector('.label')")["bottom"]


def test_the_conversations_of_the_menu_sit_under_the_day_they_last_moved(chrome: Devtools) -> None:
	with drawer_of_days(chrome) as phone:
		assert phone.run("""[...document.getElementById('list').children]
			.map((node) => node.querySelector('.label, span').textContent)""") == [
			"Today", "Plan 2", "Plan 3", "Yesterday", "Plan 4", "Jan 1", "Missions",
		]


def test_a_row_dragged_right_offers_to_rename_or_delete_it_and_one_dragged_left_closes_the_menu(chrome: Devtools) -> None:
	with drawer_of_days(chrome) as phone:
		actions = """[...document.querySelectorAll('.row-actions button')]
			.filter((button) => button.checkVisibility({ visibilityProperty: true }))"""
		assert phone.run(f"{actions}.length") == 0
		x, y = map(round, phone.middle(row(2)))
		phone.swipe((x - 60, y), (x + 100, y))
		assert phone.run(f"{actions}.map((button) => button.ariaLabel)") == ["Rename the conversation", "Delete the conversation"]
		# News of the hub draws the list again, the row staying open
		tell(phone, {"kind": "event", "conversation": "c3", "event": {"id": 1, "kind": "prompt", "text": "Go.", "at": 1}})
		eventually(lambda: phone.run(f"{row(3)}.textContent.includes('working')"), "the list drawn again")
		assert phone.run(f"{actions}.length") == 2
		# Back over it, the row closes and the menu stays
		phone.swipe((x + 60, y), (x - 80, y))
		assert phone.run(f"{actions}.length") == 0
		assert phone.run("document.getElementById('drawer').classList.contains('open')")

		phone.swipe((x - 60, y), (x + 100, y))
		phone.press(f"{actions}[0]")
		eventually(lambda: phone.run("document.querySelector('.question-dialog input')?.value") == "Plan 2", "the new name asked")
		phone.run("document.querySelector('.question-dialog').close()")

		x, y = map(round, phone.middle(row(3)))
		phone.swipe((x + 100, y), (x - 180, y))
		eventually(lambda: not phone.run("document.getElementById('drawer').classList.contains('open')"), "the menu to close")


def test_deleting_a_day_deletes_its_conversations_once_a_large_warning_is_accepted(chrome: Devtools) -> None:
	with drawer_of_days(chrome) as phone:
		deleted = "(window.__sent || []).filter((each) => each.kind === 'delete').map((each) => each.conversation)"
		bin_today = "document.querySelector('#list .day button')"
		phone.press(bin_today)
		warned = str(phone.run("document.querySelector('dialog.bulk[open]').textContent"))
		assert "Delete all (2)" in warned and "Plan 2" in warned and "Plan 3" in warned
		phone.press("document.querySelector('dialog.bulk button:not(.danger)')")
		assert phone.run(deleted) == []

		phone.press(bin_today)
		phone.press("document.querySelector('dialog.bulk button.danger')")
		eventually(lambda: phone.run(deleted) == ["c2", "c3"], "both to be deleted")


PLAN: list[JsonDict] = [
	{"id": "root", "title": 'Plan "A"'},
	{"id": "b", "parent": "root", "title": "Branch", "note": "A note", "color": "blue"},
	{"id": "c", "parent": "b", "title": "Leaf", "image": "a.png"},
	{"id": "d", "parent": "root", "title": "Folded", "collapsed": True},
	{"id": "e", "parent": "d", "title": "Inside the fold"},
	{"id": "f", "parent": "root", "title": ""},
]
""" A map with a note, a picture and a folded branch. """
TAKEN: str = """window.__blobs = []; window.__names = [];
	const made = URL.createObjectURL.bind(URL);
	URL.createObjectURL = (blob) => { window.__blobs.push(blob); return made(blob); };
	HTMLAnchorElement.prototype.click = function () { window.__names.push(this.download); };
	window.print = () => (window.__printed = true);
	const fetched = window.fetch;
	window.fetch = async (url, init) => {
		if (!String(url).startsWith("/api/images/")) return fetched(url, init);
		const canvas = new OffscreenCanvas(40, 40);
		const context = canvas.getContext("2d");
		context.fillStyle = "#f00";
		context.fillRect(0, 0, 40, 40);
		return new Response(await canvas.convertToBlob());
	};"""
""" Keeps what the page downloads or prints instead of letting it out, and gives the map's picture. """


def exported(page: Gestures, choice: str) -> None:
	""" Picks `choice` in the export menu of the open map, and waits for what it makes. """
	count = page.run("window.__names.length + (window.__printed ? 1 : 0)")
	assert isinstance(count, int)
	page.press("document.getElementById('map-export')")
	page.press(f"[...document.querySelectorAll('#map-export-menu button')].find((row) => row.textContent.includes('{choice}'))")
	eventually(lambda: page.run("window.__names.length + (window.__printed ? 1 : 0)") != count, f"the {choice} export")


def test_the_open_map_leaves_as_a_picture_a_document_or_a_print(chrome: Devtools) -> None:
	with with_maps(chrome, PLAN, touch=True) as phone:
		phone.run(TAKEN)
		# The hub serves its page under this policy, which the pictures drawn must pass
		phone.run(f"""const policy = document.createElement("meta");
			policy.httpEquiv = "Content-Security-Policy";
			policy.content = {json.dumps(SECURITY_HEADERS["Content-Security-Policy"])};
			document.head.append(policy);""")
		map_opened(phone)

		for choice, kind in (("PNG", "image/png"), ("JPG", "image/jpeg")):
			exported(phone, choice)
			drawn = phone.run(f"""(async () => {{
				const picture = await createImageBitmap(window.__blobs.findLast((blob) => blob.type === "{kind}"));
				const context = new OffscreenCanvas(picture.width, picture.height).getContext("2d");
				context.drawImage(picture, 0, 0);
				const {{ data }} = context.getImageData(0, 0, picture.width, picture.height);
				let red = 0;
				const colors = new Set();
				for (let at = 0; at < data.length; at += 4) {{
					if (data[at] > 200 && data[at + 1] < 60 && data[at + 2] < 60) red++;
					colors.add(`${{data[at] >> 5}},${{data[at + 1] >> 5}},${{data[at + 2] >> 5}}`);
				}}
				const pixel = (x, y) => String(context.getImageData(x, y, 1, 1).data);
				let cut = 0;
				for (let y = 0; y < picture.height; y++)
					for (const x of [0, picture.width - 1]) if (pixel(x, y) !== pixel(0, 0)) cut++;
				return [picture.width, picture.height, colors.size, red, cut];
			}})()""")
			assert stp.is_generic_instance(drawn, list[int])
			width, height, colors, red, cut = drawn
			assert width > 400 and height > 100 and colors > 5, drawn
			assert red > 1000, "the picture of the idea to be drawn"
			assert choice != "PNG" or not cut, "nothing of the map to reach the sides of the picture"

		text = "window.__blobs.findLast((blob) => blob.type === 'text/markdown').text()"
		exported(phone, "Markdown")
		markdown = str(phone.run(text))
		assert markdown.startswith('# Plan "A"\n') and "- Branch" in markdown and "  - Leaf" in markdown
		assert "A note" in markdown and "Inside the fold" in markdown and "![](data:image/png;base64," in markdown

		exported(phone, "Mermaid")
		mermaid = str(phone.run(text))
		assert mermaid.startswith("```mermaid\nmindmap\n") and "Inside the fold" in mermaid
		assert 'root(("Plan #quot;A#quot;"))' in mermaid and '[" "]' in mermaid and '[""]' not in mermaid
		assert phone.run("window.__names") == ['Plan  A.png', 'Plan  A.jpg', 'Plan  A.md', 'Plan  A.mermaid.md']

		exported(phone, "PDF")
		phone.call("Emulation.setEmulatedMedia", {"media": "print"})
		shown = "[...document.body.children].filter((node) => node.checkVisibility()).map((node) => node.className)"
		assert phone.run(shown) == ["print-map"]
		phone.call("Emulation.setEmulatedMedia", {"media": ""})


def test_the_long_lines_of_code_wrap_at_a_tap_for_every_block_until_tapped_again(chrome: Devtools) -> None:
	long = "```sh\n" + "make " * 40 + "\n```"
	events: list[JsonDict] = [
		{"id": 1, "kind": "reply", "text": long, "at": 1}, {"id": 2, "kind": "reply", "text": "```\nls\n```", "at": 2},
	]
	with driven(chrome, events, "pre", touch=True) as phone:
		overflows = "[...document.querySelectorAll('.msg pre')].map((pre) => pre.scrollWidth > pre.clientWidth)"
		wraps = "[...document.querySelectorAll('.msg .wrap')].map((button) => Boolean(button.offsetParent))"
		eventually(lambda: phone.run(wraps) == [True, False], "a button on the block whose lines are cut only")
		assert phone.run(overflows) == [True, False]
		# The buttons have a row of their own above the code
		assert phone.run("""(() => {
			const range = document.createRange();
			range.selectNodeContents(document.querySelector('.msg pre').firstChild);
			return document.querySelector('.code-tools').getBoundingClientRect().bottom <= range.getClientRects()[0].top;
		})()""")
		phone.press("document.querySelector('.msg .wrap')")
		assert phone.run(overflows) == [False, False]
		event(phone, id=3, kind="reply", text=long, at=3)
		eventually(lambda: phone.run(wraps) == [True, False, True], "the new block to be wrapped too")
		assert phone.run(overflows) == [False, False, False]
		phone.press("document.querySelector('.msg .wrap')")
		assert phone.run(overflows) == [True, False, True]


def test_a_block_opened_with_four_marks_shows_the_code_block_inside_it(chrome: Devtools) -> None:
	message = "Put this:\n```py\nx = 1\n```\nand build"
	events: list[JsonDict] = [
		{"id": 1, "kind": "reply", "text": f"To send:\n````text\n{message}\n````\nThen ```ls``` it.", "at": 1},
		{"id": 2, "kind": "reply", "text": f"````text\n{message}", "at": 2},
	]
	with driven(chrome, events, "pre", touch=True) as phone:
		blocks = phone.run("[...document.querySelectorAll('.msg pre')].map((pre) => pre.textContent)")
		assert blocks == [f"{message}\n", "ls", message]
		prose = phone.run("[...document.querySelectorAll('.msg p')].map((line) => line.textContent.trim())")
		assert prose == ["To send:", "Then", "it."]


SHOWN: str = """["drawer", "context", "more-menu", "settings", "maps", "map-area", "map-style", "map-versions"].filter((id) => {
	const node = document.getElementById(id);
	return id === "drawer" || id === "more-menu" ? node.classList.contains("open") : !node.closest("[hidden]");
})"""
""" The layers that cover the conversation of a phone. """


def still(page: Gestures) -> None:
	""" Waits for the panels to stop sliding, which a tap aimed before then misses. """
	page.frames()
	eventually(lambda: page.run("!document.getAnimations().length"), "the panels to stop moving")


def covered(page: Gestures, button: str, layers: list[str]) -> None:
	""" Taps the element of selector `button`, and waits for `layers` to cover the conversation. """
	page.press(f"document.querySelector({json.dumps(button)})")
	eventually(lambda: page.run(SHOWN) == layers, f"{layers} after {button}")
	still(page)


def backed(page: Gestures, layers: list[str]) -> None:
	""" Presses Escape, which Chrome takes as it takes the back button of Android, and checks what is left. """
	for kind in ("rawKeyDown", "keyUp"):
		page.call("Input.dispatchKeyEvent", {"type": kind, "key": "Escape", "windowsVirtualKeyCode": 27})
	still(page)
	assert page.run(SHOWN) == layers


def test_the_back_button_of_a_phone_closes_what_lies_on_top_one_layer_at_a_time(chrome: Devtools) -> None:
	history: list[JsonDict] = [{"revision": 0, "device": "", "at": 1, "changes": 0}]
	# The history comes first: a key answers every path it starts
	with hub_page(chrome, {
		"/api/maps/a/history": history,
		"/api/maps/a": {"revision": 0, "ideas": PLAN},
		"/api/maps": [{"id": "a", "title": "Plan", "ideas": len(PLAN), "updated": 1}],
	}) as phone:
		# The button of Android reaches no key handler of the page, as Escape otherwise would
		phone.run("addEventListener('keydown', (event) => event.stopPropagation(), true)")
		for button, layers in (("#menu", ["drawer"]), ("#toggle-context", ["context"]), ("#more", ["more-menu"])):
			covered(phone, button, layers)
			backed(phone, [])

		# A dialog over a layer closes alone
		covered(phone, "#menu", ["drawer"])
		phone.press("document.querySelector('.day button')")
		eventually(lambda: phone.run("!!document.querySelector('dialog.bulk[open]')"), "the deletion to be asked")
		backed(phone, ["drawer"])
		assert phone.run("!!document.querySelector('dialog[open]')") is False
		covered(phone, "#open-settings", ["settings"])
		backed(phone, [])

		covered(phone, "#menu", ["drawer"])
		covered(phone, "#open-maps", ["maps"])
		eventually(lambda: phone.run("!!document.querySelector('.map-open')"), "the list of maps")
		covered(phone, ".map-open", ["maps", "map-area"])
		covered(phone, "#map-history", ["maps", "map-area", "map-versions"])
		backed(phone, ["maps", "map-area"])
		covered(phone, ".idea[data-id='root']", ["maps", "map-area"])
		covered(phone, "[data-act='style']", ["maps", "map-area", "map-style"])
		for layers in (["maps", "map-area"], ["maps"], []):
			backed(phone, layers)

