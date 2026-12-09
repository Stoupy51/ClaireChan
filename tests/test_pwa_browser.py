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
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pytest
from stouputils.typing import JsonDict
from waiting import eventually
from websockets.sync.client import ClientConnection, connect

from clairechan.hub.store import Conversation, Store

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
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
MOCK: str = """
window.__errors = [];
window.addEventListener("error", (event) => window.__errors.push(String(event.message)));
window.addEventListener("unhandledrejection", (event) => window.__errors.push(String(event.reason)));
const face = location.search.startsWith("?face") ? "data:image/png;base64,iVBORw0KGgo=" : "";
const hello = {
	kind: "hello", runners: ["pc"], limits: {}, voice: "", busy: [], speech: false, queues: {}, late: [], matrix: null,
	appearance: { name: "Claire", face }, machines: { pc: "PC" },
	conversations: [
		{ id: "c1", title: "Missions", runner: "pc", account: "", updated: 2, cwd: "", session: "s1", child: "" },
		{ id: "child-1", title: "Skills pack", runner: "pc", account: "", updated: 1, cwd: "work", session: "s2", child: "done" },
		{ id: "c2", title: "Reports", runner: "pc", account: "", updated: 0, cwd: "", session: "s3", child: "" },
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
	send(line) { (window.__sent ??= []).push(JSON.parse(line)); }
	close() {}
};
localStorage.setItem("claire.token", "token");
localStorage.setItem("claire.lang", "en");
if (!["?heard", "?new", "?dictated"].includes(location.search)) {
	setTimeout(() => document.getElementById("open-consumption").click(), 800);
}
if (location.search === "?new") setTimeout(() => {
	const model = document.querySelector("#where select");
	model.value = "haiku";
	model.onchange();
	document.getElementById("text").value = "Salut";
	document.getElementById("composer").requestSubmit();
}, 1000);
if (location.search === "?pictured") setTimeout(() => {
	const message = { kind: "event", type: "prompt", conversation: "child-1", id: 2, images: ["a.png"], at: 2 };
	window.__socket.onmessage({ data: JSON.stringify({ ...message, text: "Regarde. (pictures: C:\\\\captures\\\\pasted-1.png)" }) });
}, 1500);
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
// A dictation held on the microphone, the hub's answer standing in for Whisper, while the cursor rests after "Ask"
const dictated = {};
let before = 0;
if (location.search === "?dictated") {
	Object.defineProperty(navigator, "mediaDevices", { value: { getUserMedia: async () => ({}) } });
	window.MediaRecorder = class {
		mimeType = "audio/webm";
		start() {}
		stop() {
			this.ondataavailable({ data: new Blob(["audio"]) });
			this.onstop();
		}
	};
	const fetched = window.fetch;
	const said = { text: `Stoupy${", then merge it into dev once every check passes".repeat(6)}` };
	const answer = () => Promise.resolve(new Response(JSON.stringify(said)));
	window.fetch = (path, init) => (path === "/api/transcribe" ? answer() : fetched(path, init));
	const box = () => document.getElementById("text");
	const hold = (kind) => document.getElementById("mic").dispatchEvent(new PointerEvent(kind, { cancelable: true }));
	setTimeout(() => {
		box().value = "Ask to review the PR.";
		box().setSelectionRange(3, 3);
		before = box().offsetHeight;
		hold("pointerdown");
	}, 1500);
	setTimeout(() => hold("pointerup"), 2000);
	setTimeout(() => Object.assign(dictated, {
		value: box().value, focused: document.activeElement === box(), grew: box().offsetHeight > before,
	}), 2500);
}
setTimeout(() => {
	const report = document.createElement("pre");
	report.id = "report";
	const text = (id) => document.getElementById(id).innerText;
	report.textContent = JSON.stringify({
		errors: window.__errors, list: text("list"), children: text("children"), consumption: text("consumption-body"),
		banner: text("offline"), pairing: text("pairing-error"), card, heard, dictated,
		composer: ["composer", "attach"].map((id) => document.getElementById(id).hidden),
		placeholder: document.getElementById("text").placeholder,
		pickers:[...document.querySelectorAll("#where select")].map((select) => [...select.options].map((option) => option.value)),
		sent: (window.__sent || []).filter((message) => message.kind === "prompt"),
		pictured: [...document.querySelectorAll("details.child-prompt:has(.pictures)")].flatMap((node) => [
			node.querySelectorAll(".pictures > *").length,
			node.querySelector("p")?.textContent,
		]),
		faces:[...document.querySelectorAll("img[src]")].map(
			(image) => `${image.closest("dialog, .drawer, .empty, .from")?.className} ${image.src}`,
		),
	});
	document.body.append(report);
}, 3000);
"""
QUESTIONS_MOCK: str = """
window.__errors = [];
window.addEventListener("error", (event) => window.__errors.push(String(event.message)));
const sent = [];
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
setTimeout(() => {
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
}, 2500);
"""
CHROME: tuple[str, ...] = (
	"--headless=new", "--disable-gpu", "--no-sandbox", "--no-first-run", "--disable-background-networking", "--lang=en-US",
)
""" How the tests start Chrome: headless, in English, and without the requests of its own services, which slow every start. """
COLOR: JsonDict = {
	"header": "Color", "question": "Which color?", "multiSelect": False,
	"options": [{"label": "Red", "description": "Warm"}, {"label": "Blue", "description": ""}],
}
CHECKS: JsonDict = {
	"header": "Checks", "question": "Which checks?", "multiSelect": True,
	"options": [{"label": "Tests", "description": ""}, {"label": "Lint", "description": ""}],
}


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
				browser(), *CHROME, f"--user-data-dir={tmp_path / 'profile'}", "--virtual-time-budget=8000", "--dump-dom", f"http://127.0.0.1:{server.server_port}/{query}",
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


def test_a_sister_session_takes_text_and_pictures_and_its_brief_stays_open_while_its_steps_arrive(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?child#conversation=child-1")
	assert report["errors"] == []
	assert report["card"] == [True, True]
	assert (report["composer"], report["placeholder"]) == ([False, False], "Write to the sister session")


def test_a_conversation_offers_to_pick_its_model_and_effort(tmp_path: Path) -> None:
	report = report_of(tmp_path, "#conversation=c1")
	assert report["errors"] == []
	assert report["pickers"] == [["", "opus", "sonnet", "fable", "haiku"], ["", "low", "medium", "high", "xhigh", "max"]]


def test_a_new_conversation_sends_the_picked_model_with_its_first_prompt(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?new")
	assert report["errors"] == []
	assert report["sent"] == [{"kind": "prompt", "conversation": "", "text": "Salut", "images": [], "runner": "pc",
		"model": "haiku", "effort": ""}]


def test_a_picture_sent_to_a_sister_session_shows_as_a_thumbnail_in_place_of_its_path(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?pictured#conversation=child-1")
	assert report["errors"] == []
	assert report["pictured"] == [1, "Regarde."]


def test_only_a_corrected_prompt_has_a_mark_that_shows_both_versions_and_hides_them_again(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?heard#conversation=c1")
	assert report["errors"] == []
	assert [look["marks"] for look in report["heard"]] == [1, 1, 1]
	assert all(look["width"] <= 320 for look in report["heard"])
	assert [look["shown"] for look in report["heard"]] == [[], ["HEARD\nRestart the Cooper Netties pods.", "CORRECTED"], []]
	assert not any(look["overflow"] for look in report["heard"])


def test_a_dictation_is_written_at_the_cursor_of_the_message_box_and_waits_to_be_sent(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?dictated")
	said = f"Stoupy{', then merge it into dev once every check passes' * 6}"
	assert report["dictated"] == {"value": f"Ask {said} to review the PR.", "focused": True, "grew": True}
	assert (report["errors"], report["sent"]) == ([], [])


def test_every_image_of_her_takes_the_face_the_pc_sent(tmp_path: Path) -> None:
	sent = "data:image/png;base64,iVBORw0KGgo="
	empty, written = report_of(tmp_path, "?face"), report_of(tmp_path, "?face#conversation=c2")
	assert empty["errors"] == written["errors"] == []
	assert {face.rsplit(" ", 1)[0] for face in empty["faces"]} >= {"drawer", "empty", ""}
	assert {face.rsplit(" ", 1)[0] for face in written["faces"]} >= {"from"}
	assert all(face.endswith(f" {sent}") for face in empty["faces"] + written["faces"])


def test_her_images_keep_claire_s_icon_while_the_hub_has_no_face(tmp_path: Path) -> None:
	faces = report_of(tmp_path)["faces"]
	assert faces and all(face.endswith("/static/icon-192.png") for face in faces)


def test_a_hub_that_stays_out_of_reach_is_told_on_the_page(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?unreachable")
	assert report["errors"] == []
	assert "unreachable" in report["banner"]


def test_a_refused_token_is_told_in_the_pairing_dialog(tmp_path: Path) -> None:
	report = report_of(tmp_path, "?refused")
	assert report["errors"] == []
	assert "refused this device's token" in report["pairing"]


def answered_on_the_card(tmp_path: Path, questions: list[JsonDict], steps: str) -> JsonDict:
	""" The labels of the choices the card of a call asking `questions` shows, and the verdicts sent once `steps` are done.
	A step touches a choice by its label, or `type:<question>:<text>` types into the field of a question from 0 and presses Enter. """
	return shown(tmp_path, serve({"/api/conversations/c1/events": [asked(questions)]}, QUESTIONS_MOCK), "?" + steps)


def asked(questions: list[JsonDict]) -> JsonDict:
	""" The event of a call to AskUserQuestion waiting for the user, as the hub sends it. """
	detail: JsonDict = {
		"tool": "Ask you questions", "name": "AskUserQuestion", "server": "", "subtitle": "", "fields": [], "hidden": 0,
	}
	return {
		"id": 1, "kind": "asked", "at": time.time(), "request": "r1", "tool": "AskUserQuestion", "input": {"questions": questions},
		"detail": detail | {"questions": questions},
	}


def test_a_touch_picks_an_option_and_send_sends_it(tmp_path: Path) -> None:
	report = answered_on_the_card(tmp_path, [COLOR], "Send,Red,Blue,Send")
	assert report["errors"] == []
	assert report["shown"] == ["Red", "Blue", "...", "Chat about this", "Send"]
	verdict = {"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": True, "answers": {"Which color?": "Blue"}}
	assert report["verdicts"] == [verdict]


def test_the_answer_typed_in_the_field_goes_with_enter(tmp_path: Path) -> None:
	report = answered_on_the_card(tmp_path, [COLOR], "Red,type:0:Dark green")
	assert report["verdicts"][0]["answers"] == {"Which color?": "Dark green"}


def test_chat_about_this_refuses_the_questions(tmp_path: Path) -> None:
	report = answered_on_the_card(tmp_path, [COLOR], "Chat about this,Send")
	assert report["verdicts"] == [{"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": False}]


def test_several_questions_go_once_each_has_an_answer(tmp_path: Path) -> None:
	report = answered_on_the_card(tmp_path, [CHECKS, COLOR], "Tests,type:0:Docs,Send,Red,Send")
	assert report["shown"] == ["Tests", "Lint", "...", "Red", "Blue", "...", "Chat about this", "Send"]
	assert report["verdicts"] == [{
		"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": True,
		"answers": {"Which checks?": "Tests, Docs", "Which color?": "Red"},
	}]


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
	A prompt typed has no mark. """
	mark = 'document.querySelector(".heard-mark")'
	corrected, misheard = "Restart the Kubernetes pods.", "Restart the Cooper Netties pods."
	both: JsonDict = {"marks": 1, "said": [misheard, corrected], "versions": ["HEARD", "CORRECTED"], "errors": []}
	with driven(chrome, EVENTS["/api/conversations/c1/events"], ".heard-mark", touch) as thread:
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

