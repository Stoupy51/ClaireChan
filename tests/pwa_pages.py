""" What the tests of the phone page in a browser share: Chrome, the hub serving the page with a mock of its socket, its histories. """
# Imports
import json
import mimetypes
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest
from stouputils.typing import JsonDict
from waiting import eventually
from websockets.sync.client import ClientConnection, connect

from clairechan.hub.appearance import service_worker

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
	"/api/conversations/c2/events": [{"id": 1, "kind": "prompt", "text": "Read the report", "origin": "child", "at": 1}],
}
""" The history of each conversation the hub serves: a spoken prompt Haiku corrected, one typed, and one the app wrote. """
ROOT_FILES: dict[str, str] = {
	"/manifest.webmanifest": "manifest.webmanifest", "/face.png": "icon-192.png", "/favicon.ico": "icon-192.png",
}
""" The files of the shell the hub serves at the root, which its service worker keeps, as a file of `STATIC`. """
LOAD: str = """JSON.stringify({
	address: location.href, state: document.readyState, errors: window.__errors,
	files: performance.getEntriesByType("resource").map((entry) => `${entry.responseStatus} ${entry.name}`),
})"""
""" What a page tells of its load: its address and state, its errors, and each file it fetched with its status, 0 when refused. """
LACKING: str = """(
	document.readyState === "complete" && performance.getEntriesByType("resource").some((entry) => !entry.responseStatus)
)"""
""" Whether the page ended its load without one of its files, which Chrome does not always tell by an event. """
QUESTIONS_MOCK: str = """
window.__errors = [];
window.addEventListener("error", (event) => window.__errors.push(String(event.message)));
// Each step counts from when the test starts the page's virtual clock, once its modules are loaded and its socket open
const ready = new Promise((resolve) => (window.__go = resolve));
const after = (ms, act) => ready.then(() => setTimeout(act, ms));
const sent = [];
// The page counts its loads, the first one being told by a hub of another version when asked
const loads = Number(localStorage.getItem("loads") || 0) + 1;
localStorage.setItem("loads", loads);
const hello = {
	kind: "hello", protocol: location.search.startsWith("?outdated") && loads === 1 ? 2 : 1,
	runners: ["pc"], limits: {}, voice: "", busy: [], speech: false, queues: {}, late: [], matrix: null,
	accounts: { names: [], preferred: "", versions: { pc: { opus: "5.5", sonnet: "5.5", fable: "5.2", haiku: "5.5" } } },
	appearance: { name: "Claire", face: "" }, machines: { pc: "PC" },
	conversations: [{ id: "c1", title: "Missions", runner: "pc", account: "", updated: 2, cwd: "", session: "s1", child: "" }],
};
window.WebSocket = class {
	static OPEN = 1;
	readyState = 1;
	constructor() {
		window.__socket = this;
		const greet = () => {
			this.onmessage({ data: JSON.stringify(hello) });
			window.__greeted = true;
		};
		// A page with a draft is greeted by its test once the draft is typed
		if (location.search === "?outdated-typing" && loads === 1) window.__greet = greet;
		else setTimeout(greet, 100);
	}
	send(data) {
		sent.push(JSON.parse(data));
		window.__sent = sent;
	}
	close() {}
};
for (const [key, value] of Object.entries({ token: "token", lang: "en", current: "c1" })) localStorage.setItem(`claire.${key}`, value);
// An image that loads scrolls the thread to its bottom, which moves a choice between the press and the release of the mouse
const loaded = new Set();
for (const kind of ["load", "error"]) document.addEventListener(kind, (event) => loaded.add(event.target), true);
const settled = () => document.fonts.status === "loaded" && [...document.images].every((image) => !image.src || loaded.has(image));
const choices = () => [...document.querySelectorAll(".ask .option, .ask .send")];
const label = (node) => node.querySelector("input")?.placeholder ?? (node.querySelector(".body > span") ?? node).textContent;
const press = (text) => choices().find((node) => label(node) === text).click();
const type = (place, text) => {
	const field = document.querySelectorAll(".ask .own-answer input")[place];
	field.value = text;
	field.dispatchEvent(new Event("input"));
	field.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }));
};
const steps = location.search.slice(1).split(",").filter(Boolean).map(decodeURIComponent);
after(2500, () => {
	const shown = choices().map(label);
	try {
		for (const step of steps) step.startsWith("type:") ? type(...step.slice(5).split(":")) : press(step);
	} catch (error) {
		window.__errors.push(String(error));
	}
	const report = document.createElement("pre");
	report.id = "report";
	report.textContent = JSON.stringify({ errors: window.__errors, shown, verdicts: sent.filter((each) => each.kind === "verdict") });
	document.body.append(report);
});
"""
MICROPHONE: str = """
window.__tracks = [];
Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: async () => {
	if (window.__refuse) throw new DOMException("refused", "NotAllowedError");
	const context = new AudioContext();
	const tone = context.createOscillator();
	const microphone = context.createMediaStreamDestination();
	tone.connect(microphone);
	tone.start();
	// Silent until the finger lifts, as the page's own context is: a real microphone needs no gesture
	context.resume();
	addEventListener("pointerup", () => context.resume());
	window.__tracks.push(...microphone.stream.getTracks());
	return microphone.stream;
} } });
"""
""" A tone in place of the microphone, whose tracks a test reads, refused when it sets `__refuse`. """
CHROME: tuple[str, ...] = (
	"--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", "--disable-background-networking", "--lang=en-US",
	"--disable-component-update", "--disable-extensions", "--disable-default-apps", "--disable-sync", "--disable-breakpad",
	"--disable-features=SpareRendererForSitePerProcess,Translate,MediaRouter,OptimizationHints",
)
""" How the tests start Chrome: headless, in English, without the services of its own, which slow every start and wake its updater,
nor the processes it keeps ready for pages to come, half of those the tests started. """
COLOR: JsonDict = {
	"header": "Color", "question": "Which color?", "multiSelect": False,
	"options": [{"label": "Red", "description": "Warm"}, {"label": "Blue", "description": ""}],
}
CHECKS: JsonDict = {
	"header": "Checks", "question": "Which checks?", "multiSelect": True,
	"options": [{"label": "Tests", "description": ""}, {"label": "Lint", "description": ""}],
}


# Functions
class PageServer(ThreadingHTTPServer):
	""" A server that queues every connection the page opens at once to load its modules, more than the 5 it would by default.
	Windows refuses the others: the page then never runs, its first module failing to load. """
	request_queue_size: int = 64


def browser() -> str:
	found = next((path for name in BROWSERS if (path := shutil.which(name))), None)
	if found is None:
		pytest.skip("no Chrome or Edge is installed")
	return found


def serve(api: dict[str, object], mock: str, *, worker: bool = False) -> PageServer:
	""" A hub that serves the page, the `mock` script that stands in for its socket, and the JSON of `api`.
	Each answer of `api` goes to the paths that start with its key, which the page reads as it would from the real hub.
	With `worker`, it serves its service worker and the files of the shell too,
	which the page then keeps for a start without network. """
	class Hub(BaseHTTPRequestHandler):
		# Chrome then keeps its connections: one per file, about 54 a page, would end up leaving Windows without ports or buffers
		protocol_version = "HTTP/1.1"
		# The headers leave with the body, which would else wait for the page to acknowledge them
		wbufsize = -1

		def do_GET(self) -> None:
			if answer := next((value for path, value in api.items() if self.path.startswith(path)), None):
				body, kind = json.dumps(answer).encode(), "application/json"
			elif self.path == "/mock.js":
				body, kind = mock.encode(), "text/javascript"
			elif worker and self.path == "/sw.js":
				body, kind = service_worker().encode(), "text/javascript"
			elif worker and self.path in ROOT_FILES:
				body, kind = (STATIC / ROOT_FILES[self.path]).read_bytes(), "application/octet-stream"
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
			# Without it, the page knows a file is whole only once the connection closes, which a reset under load cuts short
			self.send_header("Content-Length", str(len(body)))
			self.end_headers()
			self.wfile.write(body)

		def do_POST(self) -> None:
			self.rfile.read(int(self.headers["Content-Length"]))
			body = b"{}"
			self.send_response(200)
			self.send_header("Content-Type", "application/json")
			self.send_header("Content-Length", str(len(body)))
			self.end_headers()
			self.wfile.write(body)

		def log_message(self, format: str, *args: object) -> None:
			pass

	server = PageServer(("127.0.0.1", 0), Hub)
	# `shutdown` waits for the next poll, half a second apart by default
	threading.Thread(target=server.serve_forever, args=(0.01,), daemon=True).start()
	return server


class Devtools:
	""" A headless Chrome or one of its pages, driven over the DevTools protocol of its socket. """

	def __init__(self, socket: ClientConnection) -> None:
		self.socket, self.sent = socket, 0
		self.failed: list[str] = []
		""" Why each load of the page failed, as Chrome tells it once `Network.enable` is called, read with the answers. """

	def call(self, method: str, params: JsonDict | None = None) -> JsonDict:
		self.sent += 1
		self.socket.send(json.dumps({"id": self.sent, "method": method, "params": params or {}}))
		# Until the answer, the events of the page, of which only the failed loads matter
		while (message := json.loads(self.socket.recv(timeout=30))).get("id") != self.sent:
			if message.get("method") == "Network.loadingFailed":
				self.failed.append(message["params"]["errorText"])
		assert "error" not in message, message
		return message["result"]

	def run(self, script: str) -> object:
		result = self.call("Runtime.evaluate", {"expression": script, "returnByValue": True, "awaitPromise": True})
		assert "exceptionDetails" not in result, result
		return result["result"].get("value")


def devtools_address(profile: Path) -> tuple[str, ...]:
	""" The port Chrome's DevTools listen on and the path of its browser socket, or nothing until Chrome has written them into
	`profile`, which Windows refuses to read while Chrome writes it. """
	try:
		lines = (profile / "DevToolsActivePort").read_text().splitlines()
	except OSError:
		return ()
	return tuple(lines[:2]) if len(lines) > 1 else ()


def launched(tmp_path_factory: pytest.TempPathFactory) -> Generator[Devtools]:
	""" The one headless Chrome of a module, driven over the DevTools socket of the browser itself: the body of its fixture. """
	profile = tmp_path_factory.mktemp("chrome")
	process = subprocess.Popen([browser(), *CHROME, f"--user-data-dir={profile}", "--remote-debugging-port=0", "about:blank"])
	try:
		port, path = eventually(lambda: devtools_address(profile), "Chrome to write the address of its DevTools")
		with connect(f"ws://127.0.0.1:{port}{path}", max_size=None) as socket:
			yield Devtools(socket)
	finally:
		process.kill()
		process.wait(timeout=30)


@contextmanager
def opened[D: Devtools](chrome: Devtools, server: PageServer, driver: Callable[[ClientConnection], D]) -> Generator[D]:
	""" A blank page in a browsing context of its own in the `chrome` of the module, driven by the `driver` over its DevTools protocol.
	No cookie, storage or service worker of another test reaches it. Stops `server` and drops the context at the end. """
	context = chrome.call("Target.createBrowserContext")["browserContextId"]
	try:
		target = chrome.call("Target.createTarget", {"url": "about:blank", "browserContextId": context})["targetId"]
		port = chrome.socket.remote_address[1]
		with connect(f"ws://127.0.0.1:{port}/devtools/page/{target}", max_size=None) as socket:
			yield driver(socket)
	finally:
		chrome.call("Target.disposeBrowserContext", {"browserContextId": context})
		server.shutdown()
		server.server_close()


def loaded(page: Devtools, address: str) -> None:
	""" Opens `address` in `page` and waits for its mock socket, which the page opens once its modules are loaded.
	A page that lacks a file, for want of network buffers or a connection as on a busy CI runner, is loaded again, twice at most.
	When it never does, tells how the page loaded, each file with its status, and why the loads that failed did. """
	page.call("Network.enable")
	for attempt in range(3):
		page.failed.clear()
		# The address a page is already at, when it ends with a "#" part, would not load it again
		page.call("Page.navigate", {"url": "about:blank"})
		navigated = page.call("Page.navigate", {"url": address})
		assert "errorText" not in navigated, navigated
		try:
			eventually(lambda: page.run(f"Boolean(window.__socket) || {LACKING}"), "the page to open its socket, its modules loaded")
			if page.run("Boolean(window.__socket)") and "net::ERR_NO_BUFFER_SPACE" not in page.failed:
				return
		except AssertionError as error:
			raise AssertionError(f"{error}: {page.run(LOAD)}, failed loads: {page.failed}") from None
		assert attempt < 2, f"the page lacks a file: {page.run(LOAD)}, failed loads: {page.failed}"
		page.run('localStorage.removeItem("loads")')  # The mock counts its loads, which start over with this one


def shown(chrome: Devtools, server: PageServer, query: str) -> JsonDict:
	""" The report the mock script of `server` writes into the page, which a page of `chrome` loads from it.

	The page runs on the real clock while it loads its modules, whatever the load of the machine.
	It then runs on a virtual clock that runs ahead while nothing is fetched, so that the delays of the mock cost nothing.
	The mock's steps count from there, so that a page slowed down before cannot see them early. """
	with opened(chrome, server, Devtools) as page:
		loaded(page, f"http://127.0.0.1:{server.server_port}/{query}")
		page.call("Emulation.setVirtualTimePolicy", {"policy": "pauseIfNetworkFetchesPending"})
		page.run("window.__go()")
		report = eventually(lambda: page.run('document.getElementById("report")?.textContent'), "the page to write its report")
	return json.loads(str(report))


def asked(questions: list[JsonDict]) -> JsonDict:
	""" The event of a call to AskUserQuestion waiting for the user, as the hub sends it. """
	detail: JsonDict = {
		"tool": "Ask you questions", "name": "AskUserQuestion", "server": "", "subtitle": "", "fields": [], "hidden": 0,
	}
	return {
		"id": 1, "kind": "asked", "at": time.time(), "request": "r1", "tool": "AskUserQuestion", "input": {"questions": questions},
		"detail": detail | {"questions": questions},
	}

