""" The phone page runs in a real browser: it loads without a script error, lists conversations and draws its consumption page. """
# Imports
import html
import json
import mimetypes
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.request import urlopen

import pytest
from stouputils.typing import JsonDict
from websockets.sync.client import ClientConnection, connect

from clairechan.hub.store import Conversation, Store

# Constants
STATIC: Path = Path(__file__).parent.parent / "src" / "clairechan" / "hub" / "static"
BROWSERS: tuple[str, ...] = (
	"google-chrome", "chromium", "chromium-browser", "chrome", "msedge",
	r"C:\Program Files\Google\Chrome\Application\chrome.exe", r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
)
MODULE: str = '<script type="module"'
MOCKED: str = '<script src="/mock.js"></script>'
EVENTS: dict[str, list[JsonDict]] = {
	"/api/conversations/child-1/events": [{"id": 1, "kind": "prompt", "text": "Write it", "at": 1}],
	"/api/conversations/c1/events": [
		{"id": 1, "kind": "prompt", "text": "Restart the Kubernetes pods.", "heard": "Restart the Cooper Netties pods.", "at": 1},
		{"id": 2, "kind": "reply", "text": "Done.", "at": 2},
		{"id": 3, "kind": "prompt", "text": "Typed on the phone, already right.", "at": 3},
	],
}
""" The history of each conversation the hub serves: a spoken prompt Haiku corrected, and one typed. """
MOCK: str = """
window.__errors = [];
window.addEventListener("error", (event) => window.__errors.push(String(event.message)));
window.addEventListener("unhandledrejection", (event) => window.__errors.push(String(event.reason)));
const hello = {
	kind: "hello", runners: ["pc"], limits: {}, voice: "", busy: [], speech: false, queues: {}, late: [], matrix: null,
	appearance: { name: "Claire", face: "" }, machines: { pc: "PC" },
	conversations: [
		{ id: "c1", title: "Missions", runner: "pc", account: "", updated: 2, cwd: "", session: "s1", child: "" },
		{ id: "child-1", title: "Skills pack", runner: "pc", account: "", updated: 1, cwd: "work", session: "s2", child: "done" },
	],
};
const closing = { "?unreachable": 1006, "?refused": 4401 }[location.search];
window.WebSocket = class {
	static OPEN = 1;
	readyState = 1;
	constructor() {
		window.__socket = this;
		setTimeout(() => (closing ? this.onclose({ code: closing }) : this.onmessage({ data: JSON.stringify(hello) })), 100);
	}
	send() {}
	close() {}
};
localStorage.setItem("claire.token", "token");
localStorage.setItem("claire.lang", "en");
if (location.search !== "?heard") setTimeout(() => document.getElementById("open-consumption").click(), 800);
// A step of the sister session arrives while its brief is read, then again after the user closed and reopened it
const card = [];
const step = (id) => {
	const message = { kind: "event", type: "tool", conversation: "child-1", id, tool: "Bash", input: { command: "ls" } };
	window.__socket.onmessage({ data: JSON.stringify(message) });
	card.push(document.querySelector("details.child-prompt")?.open);
};
const tap = () => document.querySelector("details.child-prompt summary")?.click();
if (location.search === "?child") [() => step(2), tap, tap, () => step(3)].forEach((act, i) => setTimeout(act, 1500 + i * 200));
// The mark of a corrected prompt, pressed twice on a page 320 pixels wide, as headless Chrome draws no narrower window than 500
const heard = [];
if (location.search === "?heard") document.documentElement.style.zoom = String(innerWidth / 320);
const look = () => heard.push({
	marks: document.querySelectorAll(".heard-mark").length,
	shown: [...document.querySelectorAll(".heard, .corrected-as")].filter((node) => node.offsetParent).map((node) => node.innerText),
	overflow: [...document.querySelectorAll("#thread *")].some((node) => node.getBoundingClientRect().right > innerWidth + 1),
	width: Math.round(document.documentElement.clientWidth / Number(document.documentElement.style.zoom)),
});
const press = () => document.querySelector(".heard-mark").click();
if (location.search === "?heard") [look, press, look, press, look].forEach((act, i) => setTimeout(act, 1500 + i * 200));
setTimeout(() => {
	const report = document.createElement("pre");
	report.id = "report";
	const text = (id) => document.getElementById(id).innerText;
	report.textContent = JSON.stringify({
		errors: window.__errors, list: text("list"), children: text("children"), consumption: text("consumption-body"),
		banner: text("offline"), pairing: text("pairing-error"), card, heard,
		composer: ["composer", "attach"].map((id) => document.getElementById(id).hidden),
		placeholder: document.getElementById("text").placeholder,
	});
	document.body.append(report);
}, 3000);
"""
THREAD_MOCK: str = """
window.__errors = [];
window.addEventListener("error", (event) => window.__errors.push(String(event.message)));
const hello = {
	kind: "hello", runners: ["pc"], limits: {}, voice: "", busy: [], speech: false, queues: {}, late: [], matrix: null,
	appearance: { name: "Claire", face: "" }, machines: { pc: "PC" },
	conversations: [{ id: "c1", title: "Missions", runner: "pc", account: "", updated: 2, cwd: "", session: "s1", child: "" }],
};
window.WebSocket = class {
	static OPEN = 1;
	readyState = 1;
	constructor() {
		window.__socket = this;
		setTimeout(() => this.onmessage({ data: JSON.stringify(hello) }), 100);
	}
	send() {}
	close() {}
};
for (const [key, value] of Object.entries({ token: "token", lang: "en", current: "c1" })) localStorage.setItem(`claire.${key}`, value);
"""
""" The page of one conversation, c1, whose history the test serves, for a Chrome driven over its DevTools protocol. """


# Functions
def browser() -> str:
	found = next((path for name in BROWSERS if (path := shutil.which(name))), None)
	if found is None:
		pytest.skip("no Chrome or Edge is installed")
	return found


def serve(api: dict[str, object], mock: str) -> ThreadingHTTPServer:
	""" A hub that serves the page, the `mock` script that stands in for its socket, and the JSON of `api`.
	Each answer of `api` goes to the paths that start with its key, which the page reads as it would from the real hub. """
	class Hub(BaseHTTPRequestHandler):
		def do_GET(self) -> None:
			if answer := next((value for path, value in api.items() if self.path.startswith(path)), None):
				body, kind = json.dumps(answer).encode(), "application/json"
			elif self.path == "/mock.js":
				body, kind = mock.encode(), "text/javascript"
			elif self.path.split("?")[0] == "/":
				page = (STATIC / "index.html").read_text(encoding="utf-8")
				body, kind = page.replace(MODULE, MOCKED + MODULE, 1).encode(), "text/html"
			elif (file := STATIC / self.path.removeprefix("/static/")).is_file() and self.path.startswith("/static/"):
				body, kind = file.read_bytes(), mimetypes.guess_type(file.name)[0] or "application/octet-stream"
			else:
				self.send_error(404)
				return
			self.send_response(200)
			self.send_header("Content-Type", kind)
			self.end_headers()
			self.wfile.write(body)

		def log_message(self, format: str, *args: object) -> None:
			pass

	server = ThreadingHTTPServer(("127.0.0.1", 0), Hub)
	threading.Thread(target=server.serve_forever, daemon=True).start()
	return server


def report_of(tmp_path: Path, query: str = "") -> JsonDict:
	""" What the page showed, in a browser that loaded it from a hub that holds a conversation and an agent's usage. """
	store = Store(tmp_path / "hub.db")
	store.save(Conversation(id="c1", title="Missions", session="s1"))
	used: JsonDict = {
		"agent": "a1", "session": "s1", "description": "Review", "model": "claude-opus-5-5", "turns": 3, "peak_context": 900,
		"input": 5, "output": 7, "cache_read": 100, "cache_write": 20, "at": time.time(),
	}
	store.set_agents([used])
	return shown(tmp_path, serve({
		"/api/usage": store.usage(0) | {"days_shown": 7, "heavy_context": 100_000},
		**EVENTS,
	}, MOCK), query)


def shown(tmp_path: Path, server: ThreadingHTTPServer, query: str) -> JsonDict:
	""" The report the mock script of `server` writes into the page, which a headless browser loads from it. """
	try:
		dumped = subprocess.run(
			[
				browser(), "--headless=new", "--disable-gpu", "--no-sandbox", f"--user-data-dir={tmp_path / 'profile'}",
				"--lang=en-US", "--virtual-time-budget=8000", "--dump-dom", f"http://127.0.0.1:{server.server_port}/{query}",
			],
			capture_output=True, text=True, check=True, timeout=120,
		).stdout
	finally:
		server.shutdown()
	match = re.search(r'<pre id="report">(.*?)</pre>', dumped, re.DOTALL)
	assert match, "the page never ran its scripts"
	return json.loads(html.unescape(match.group(1)))


def test_the_page_loads_lists_the_conversations_and_draws_the_consumption_page(tmp_path: Path) -> None:
	report = report_of(tmp_path)
	assert report["errors"] == []
	assert "Missions" in report["list"]
	assert "SISTER SESSIONS" in report["children"]
	assert "claude-opus-5-5" in report["consumption"]
	assert report["banner"] == ""


def test_a_sister_session_takes_text_and_its_brief_stays_open_while_its_steps_arrive(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?child#conversation=child-1")
	assert report["errors"] == []
	assert report["card"] == [True, True]
	assert (report["composer"], report["placeholder"]) == ([False, True], "Write to the sister session")


def test_a_hub_that_stays_out_of_reach_is_told_on_the_page(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?unreachable")
	assert report["errors"] == []
	assert "unreachable" in report["banner"]


def test_a_refused_token_is_told_in_the_pairing_dialog(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?refused")
	assert report["errors"] == []
	assert "refused this device's token" in report["pairing"]


def test_only_a_corrected_prompt_has_a_mark_that_shows_both_versions_and_hides_them_again(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?heard#conversation=c1")
	assert report["errors"] == []
	assert [look["marks"] for look in report["heard"]] == [1, 1, 1]
	assert all(look["width"] <= 320 for look in report["heard"])
	assert [look["shown"] for look in report["heard"]] == [[], ["HEARD\nRestart the Cooper Netties pods.", "CORRECTED"], []]
	assert not any(look["overflow"] for look in report["heard"])


class Gestures:
	""" A page in a headless Chrome, driven over its DevTools protocol as a user drives it: a tap of a finger on a phone
	(`touch`) or the mouse, so that what a touch or a hover cancels fails here. """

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
		result = self.call("Runtime.evaluate", {"expression": script, "returnByValue": True})
		assert "exceptionDetails" not in result, result
		return result["result"].get("value")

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
		time.sleep(0.3)

	def press(self, node: str) -> None:
		""" Taps or clicks the middle of the element the script `node` gives. """
		x, y = self.middle(node)
		if self.touch:
			self.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
			self.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
		else:
			for kind in ("mouseMoved", "mousePressed", "mouseReleased"):
				self.call("Input.dispatchMouseEvent", {"type": kind, "x": x, "y": y, "button": "left", "clickCount": 1})
		time.sleep(0.3)


@contextmanager
def driven(tmp_path: Path, events: list[JsonDict], ready: str, touch: bool) -> Generator[Gestures]:
	""" The thread of the conversation c1 whose history is `events`, once it shows `ready`, in a Chrome driven over its
	DevTools protocol, which emulates a phone and its touch screen when `touch`. """
	server = serve({"/api/conversations/c1/events": events}, THREAD_MOCK)
	profile = tmp_path / "profile"
	chrome = subprocess.Popen([
		browser(), "--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", f"--user-data-dir={profile}",
		"--lang=en-US", "--remote-debugging-port=0", "about:blank",
	])
	try:
		port = until(lambda: (profile / "DevToolsActivePort").is_file() and (profile / "DevToolsActivePort").read_text().split()[0])
		with urlopen(f"http://127.0.0.1:{port}/json/list") as answer:
			page = next(target for target in json.load(answer) if target["type"] == "page")
		with connect(page["webSocketDebuggerUrl"], max_size=None) as socket:
			driver = Gestures(socket, touch)
			if touch:
				phone: JsonDict = {"width": 390, "height": 844, "deviceScaleFactor": 3, "mobile": True}
				driver.call("Emulation.setDeviceMetricsOverride", phone)
				driver.call("Emulation.setTouchEmulationEnabled", {"enabled": True, "maxTouchPoints": 5})
			driver.call("Page.navigate", {"url": f"http://127.0.0.1:{server.server_port}/"})
			until(lambda: driver.run(f"document.querySelectorAll({json.dumps(ready)}).length"))
			yield driver
	finally:
		chrome.kill()
		chrome.wait(timeout=30)
		server.shutdown()


def until(check: Callable[[], Any], seconds: float = 30) -> Any:
	""" The first true value of `check`, tried again until `seconds` have passed. """
	deadline = time.monotonic() + seconds
	while not (value := check()):
		assert time.monotonic() < deadline, "the page never got there"
		time.sleep(0.1)
	return value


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
	tmp_path: Path, touch: bool,
) -> None:
	""" The mouse over the mark puts what Whisper heard in place of the text, until it leaves, and a finger never does.
	A click or a tap shows both versions, labelled, until the next one, and the mouse then changes nothing.
	A prompt typed has no mark. """
	mark = 'document.querySelector(".heard-mark")'
	corrected, misheard = "Restart the Kubernetes pods.", "Restart the Cooper Netties pods."
	both: JsonDict = {"marks": 1, "said": [misheard, corrected], "versions": ["HEARD", "CORRECTED"], "errors": []}
	with driven(tmp_path, EVENTS["/api/conversations/c1/events"], ".heard-mark", touch) as thread:
		if touch:
			x, y = thread.middle(mark)
			thread.call("Input.dispatchTouchEvent", {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
			assert heard(thread)["said"] == [corrected]
			thread.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
			time.sleep(0.3)
		else:
			thread.hover(mark)
			assert heard(thread) == {"marks": 1, "said": [misheard], "versions": [], "errors": []}
			thread.hover(None)
			assert heard(thread)["said"] == [corrected]
			thread.press(mark)
		assert heard(thread) == both
		if not touch:
			thread.hover(None)
			thread.hover(mark)
			assert heard(thread) == both
		thread.press(mark)
		thread.hover(None)
		assert heard(thread) == {"marks": 1, "said": [corrected], "versions": [], "errors": []}


def test_the_mark_stays_under_the_mouse_when_what_whisper_heard_is_longer_or_shorter(tmp_path: Path) -> None:
	short = "Fix it."
	long = "Open the report of the night, read what failed in the tests of the hub, and tell me which broke again since Monday."
	events: list[JsonDict] = [
		{"id": i, "kind": "prompt", "text": (short, long)[i % 4 // 2], "heard": (long, short)[i % 4 // 2], "at": i} if i % 2
		else {"id": i, "kind": "reply", "text": "Done.", "at": i}
		for i in range(1, 16)
	]
	with driven(tmp_path, events, ".heard-mark", touch=False) as thread:
		for mark, block, said in ((4, "center", long), (7, "end", short)):
			node = f'document.querySelectorAll(".heard-mark")[{mark}]'
			thread.run(f'{node}.scrollIntoView({{ block: "{block}" }})')
			before = thread.middle(node)
			thread.hover(node)
			assert (heard(thread, mark)["said"], thread.middle(node)) == ([said], before)
			thread.hover(None)

