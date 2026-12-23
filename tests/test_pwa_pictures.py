""" The viewer of the phone page, in a real browser: the order of its pictures, and where each of them lies. """
# Imports
import json

import pytest
from pwa_pages import Devtools, loaded, serve
from test_pwa_gestures import opened
from test_pwa_page import MOCK
from waiting import eventually

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
PICTURES_MOCK: str = MOCK + """
const fetchPage = window.fetch;
window.fetch = (url, options) => String(url).startsWith("/api/images/")
	? fetchPage("/static/icon-192.png") : fetchPage(url, options);
"""


# Functions
def test_a_message_takes_as_many_pictures_as_are_attached_to_it(chrome: Devtools) -> None:
	server = serve({"/api/conversations/c1/events": []}, PICTURES_MOCK)
	with opened(chrome, server, touch=False) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		page.run("""(async () => {
			const { attach } = await import("/static/js/attachments.js");
			const icon = await (await fetch("/static/icon-192.png")).blob();
			await attach(Array.from({ length: 9 }, (_, at) => new File([icon], `${at}.png`, { type: "image/png" })));
		})()""")
		eventually(lambda: page.run("document.querySelectorAll('#attachments img').length") == 9, "every picture attached")
		page.press("document.getElementById('send')")
		sent = "(window.__sent || []).find((message) => message.kind === 'prompt')?.images.length"
		eventually(lambda: page.run(sent) == 9, "every picture sent")


def test_reply_pictures_open_in_thread_order_including_on_a_phone(chrome: Devtools) -> None:
	name = "a" * 32 + ".png"
	text = f"![Quiz](/api/images/{name})\n\n`![Example](/api/images/{name})`"
	events = [{"id": 1, "kind": "prompt", "text": "Show", "images": ["other.png"], "at": 1},
		{"id": 2, "kind": "reply", "text": text, "images": [name], "at": 2}]
	server = serve({"/api/conversations/c1/events": events}, PICTURES_MOCK)
	with opened(chrome, server, touch=True) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run("document.querySelector('.hers img')?.naturalWidth"), "the reply picture to load")
		assert page.run("document.querySelectorAll('.hers img').length") == 1
		assert page.run("document.querySelector('.hers img').alt") == "Quiz"
		page.press("document.querySelector('.hers img')")
		assert page.run("document.querySelector('#viewer[open] #viewer-count').textContent") == "2/2"
		page.swipe((90, 420), (260, 420))
		assert page.run("document.querySelector('#viewer-count').textContent") == "1/2"
		page.swipe((200, 320), (200, 570))
		assert page.run("!document.querySelector('#viewer[open], #drawer.open')")


def test_the_viewer_tells_where_a_picture_lies_and_has_the_pc_show_it(chrome: Devtools) -> None:
	read, drawn = "a" * 32 + ".png", "b" * 32 + ".png"
	path = "C:\\Users\\Test\\my pictures\\shot.png"
	events = [{"id": 1, "kind": "prompt", "text": "Show", "images": ["other.png"], "at": 1},
		{"id": 2, "kind": "tool", "tool": "Read", "use": "t1", "input": {"file_path": path}, "at": 2},
		{"id": 3, "kind": "result", "use": "t1", "failed": False, "text": "", "images": [read], "at": 3},
		{"id": 4, "kind": "reply", "text": "Done", "images": [drawn], "paths": {drawn: "/home/claire/chart.png"}, "at": 4}]
	server = serve({"/api/conversations/c1/events": events}, PICTURES_MOCK)
	with opened(chrome, server, touch=True) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		eventually(lambda: page.run("document.querySelector('.thumbs img')?.naturalWidth"), "the read picture to load")
		page.press("document.querySelector('.thumbs img')")
		shown = "document.querySelector('#viewer[open] #viewer-path:not([hidden])')?.textContent"
		assert page.run(shown) == path

		page.press("document.getElementById('viewer-path')")
		sent = "JSON.stringify((window.__sent || []).filter((message) => message.kind === 'reveal'))"
		assert json.loads(str(page.run(sent))) == [{"kind": "reveal", "path": path}]
		assert page.run("Boolean(document.querySelector('#viewer[open]'))")
		page.run(f"""window.__socket.onmessage({{ data: JSON.stringify({{ kind: "located",
			request: {json.dumps(path)}, paths: [] }}) }})""")
		assert str(page.run(shown)).endswith("not found on the PC")

		# A file of the server cannot be shown by the PC, and a pasted picture has no file
		page.swipe((260, 420), (90, 420))
		assert page.run(shown) == "/home/claire/chart.png"
		assert page.run("document.getElementById('viewer-path').disabled && !window.__errors.length")
		page.swipe((260, 420), (90, 420))
		assert page.run("document.getElementById('viewer-path').hidden")


@pytest.mark.parametrize("touch", [False, True], ids=["wheel", "pinch"])
def test_the_opened_picture_zooms_and_moves_without_closing_or_turning_the_page(chrome: Devtools, *, touch: bool) -> None:
	events = [{"id": 1, "kind": "prompt", "text": "Show", "images": ["a" * 32 + ".png", "b" * 32 + ".png"], "at": 1}]
	server = serve({"/api/conversations/c1/events": events}, PICTURES_MOCK)
	with opened(chrome, server, touch=touch) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		# The last one, which the thread ends on, once both are loaded and the thread is still
		both = "[...document.querySelectorAll('#thread img')].filter((image) => image.naturalWidth).length === 2"
		eventually(lambda: page.run(both), "the pictures to load")
		page.press("[...document.querySelectorAll('#thread img')].at(-1)")
		eventually(lambda: page.run("document.querySelector('#viewer-image').naturalWidth"), "the viewer to show it")
		x, y = page.middle("document.getElementById('viewer-image')")
		placed = "new DOMMatrix(getComputedStyle(document.getElementById('viewer-image')).transform)"
		if touch:
			for kind, apart in (("touchStart", 20), ("touchMove", 60), ("touchMove", 160)):
				fingers = [{"x": x - apart, "y": y, "id": 0}, {"x": x + apart, "y": y, "id": 1}]
				page.call("Input.dispatchTouchEvent", {"type": kind, "touchPoints": fingers})
			page.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
		else:
			page.call("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y, "deltaX": 0, "deltaY": -900})
		page.frames()
		assert float(str(page.run(f"{placed}.a"))) == 8
		cross_x, cross_y = page.middle("document.getElementById('viewer-close')")
		assert page.run(f"document.elementFromPoint({cross_x}, {cross_y}).id") == "viewer-close"

		# A drag moves the zoomed picture, where it would turn the page or close the viewer at its own size
		page.swipe((300, 420), (100, 420))
		assert float(str(page.run(f"{placed}.e"))) < 0
		assert page.run("document.querySelector('#viewer[open] #viewer-count').textContent") == "2/2"

		# A first click brings the picture back to its own size, the next one closes the viewer
		page.press("document.getElementById('viewer')")
		assert page.run(f"{placed}.isIdentity && Boolean(document.querySelector('#viewer[open]'))")
		page.press("document.getElementById('viewer')")
		assert page.run("!document.querySelector('#viewer[open]') && !window.__errors.length")


def test_a_picture_waiting_in_the_composer_opens_in_the_viewer_before_it_is_sent(chrome: Devtools) -> None:
	server = serve({"/api/conversations/c1/events": []}, MOCK)
	with opened(chrome, server, touch=True) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf#conversation=c1")
		page.run("""(async () => {
			const { state } = await import("/static/js/state.js");
			const { renderAttachments } = await import("/static/js/attachments.js");
			const canvas = document.createElement("canvas");
			const blob = await new Promise((resolve) => canvas.toBlob(resolve));
			state.attachments.push({ type: "image/png", data: "", url: URL.createObjectURL(blob) });
			renderAttachments();
		})()""")
		page.press("document.querySelector('.attachment img')")
		opened_picture = "document.querySelector('#viewer[open] #viewer-image')?.src.startsWith('blob:')"
		eventually(lambda: page.run(opened_picture), "the viewer to show the picture")
		assert page.run("document.querySelectorAll('.attachment').length") == 1

