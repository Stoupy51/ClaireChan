""" The phone page runs in a real browser: it loads without a script error, lists conversations and draws its consumption page. """
# Imports
import time
from collections.abc import Generator
from contextlib import closing
from pathlib import Path

import msgspec
import pytest
from pwa_pages import CHECKS, COLOR, EVENTS, QUESTIONS_MOCK, Devtools, asked, launched, loaded, serve, shown
from stouputils.typing import JsonDict
from test_pwa_gestures import opened
from waiting import eventually

from clairechan.hub.store import Conversation, Store
from clairechan.hub_protocol import to_hub

# Constants
pytestmark: pytest.MarkDecorator = pytest.mark.browser
MOCK: str = """
window.__errors = [];
window.addEventListener("error", (event) => window.__errors.push(String(event.message)));
window.addEventListener("unhandledrejection", (event) => window.__errors.push(String(event.reason)));
// Each step counts from when the test starts the page's virtual clock, once its modules are loaded and its socket open
const ready = new Promise((resolve) => (window.__go = resolve));
const after = (ms, act) => ready.then(() => setTimeout(act, ms));
// Hovering a model row opens the efforts beside it: those are what a test then clicks
const hoverModel = (label) => {
	const rows = document.querySelectorAll("#where .menu-panel:not(.efforts):not(.advisors) [role=menuitemradio]");
	[...rows].find((item) => item.textContent === label).dispatchEvent(new PointerEvent("pointerenter", { pointerType: "mouse" }));
	return document.querySelectorAll("#where .efforts [role=menuitemradio]");
};
const face = location.search.startsWith("?face") ? "data:image/png;base64,iVBORw0KGgo=" : "";
const hello = {
	kind: "hello", protocol: 1, runners: ["pc"], limits: {}, voice: "",
	busy: [], speech: false, queues: {}, late: [], matrix: null,
	accounts: { names: [], preferred: "", versions: { pc: { opus: "5.5", sonnet: "5.5", fable: "5.2", haiku: "5.5" } } },
	appearance: { name: "Claire", face }, machines: { pc: "PC" },
	conversations: [
		{ id: "c1", title: "Missions", runner: "pc", account: "", updated: 2, cwd: "", session: "s1", child: "" },
		{ id: "child-1", title: "Skills pack", runner: "pc", account: "", updated: 1, cwd: "work", session: "s2", child: "done" },
		{ id: "c2", title: "Reports", runner: "pc", account: "", updated: 0, cwd: "", session: "s3", child: "" },
	],
};
const switching = location.search === "?switch";
if (switching) hello.busy = ["c1"];
if (location.search === "?forget") {
	hello.machines.spare = "Spare";
	after(800, () => {
		[...document.querySelectorAll("#machines button")].find((node) => node.textContent === "Forget").click();
		document.querySelector("dialog[open] button[type=submit]").click();
	});
}
if (location.search === "?codex" || switching) {
	hello.accounts = { names: ["default", "plus"], preferred: "default", by_runner: { pc: ["default", "plus"] },
		models: { pc: { plus: ["gpt-6.3-astra", "gpt-6-luna"] } } };
}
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
if (location.search === "?calls") after(1500, () => document.querySelector(".steps summary").click());
else if (!["?new", "?codex", "?switch", "?dictated", "?expired", "?perf", "?search"].includes(location.search)) {
	after(800, () => document.getElementById("open-consumption").click());
}
if (location.search === "?search") after(250, () => {
	const search = document.getElementById("search");
	search.value = "Done";
	search.dispatchEvent(new Event("input"));
	after(400, () => document.querySelector("#matches .item").click());
	after(600, () => {
		const assistant = document.getElementById("listen");
		assistant.click();
		window.__socket.onmessage({ data: JSON.stringify({ kind: "voice", conversation: "c1" }) });
		assistant.click();
	});
});
if (location.search === "?codex" || switching) after(1000, () => {
	if (document.querySelector("#where .model-button").disabled) return;
	const models = [...document.querySelectorAll("#where .menu-panel:not(.efforts):not(.advisors) [role=menuitemradio]")];
	const target = models.find((item) => item.textContent === "ChatGPT · GPT-6.3 Astra");
	if (switching) {
		target.click();
		document.querySelector("dialog[open] button[type=button]").click();
		target.click();
		const dialog = document.querySelector("dialog[open]");
		if (dialog.textContent.includes("ChatGPT") && dialog.textContent.includes("GPT-6.3 Astra")) {
			dialog.querySelector("button[type=submit]").click();
		}
		return;
	}
	target.click();
	const reviewer = document.querySelector("#where select");
	reviewer.value = "auto_review";
	reviewer.onchange();
	hoverModel("ChatGPT · GPT-6.3 Astra")[3].click();
	document.getElementById("text").value = "Salut";
	document.getElementById("composer").requestSubmit();
});
if (location.search === "?new") after(1000, () => {
	// Hovering a model opens its efforts: the default, low, medium and high
	hoverModel("Claude · Haiku 5.5")[3].click();
	document.getElementById("text").value = "Salut";
	document.getElementById("composer").requestSubmit();
});
if (location.search === "?pictured") after(1500, async () => {
	const { state } = await import("/static/js/state.js");
	const canvas = document.createElement("canvas");
	state.attachments.push({ type: "image/jpeg", data: canvas.toDataURL("image/jpeg").split(",")[1], url: "" });
	submitChild("Regarde.");
	const text = "Regarde. (pictures: C:\\\\captures\\\\pasted-1.png)";
	const event = { kind: "prompt", id: 2, images: ["a.png"], at: 2, text };
	window.__socket.onmessage({ data: JSON.stringify({ kind: "event", conversation: "child-1", event }) });
});
// A step of the sister session arrives while its brief is read, then again after the user closed and reopened it
const card = [];
const copies = [];
function submitChild(text) {
	document.getElementById("text").value = text;
	document.getElementById("composer").requestSubmit();
	copies.push(document.querySelectorAll(".child-prompt[open] .pictures img").length);
	copies.push(countCopies(text));
}
const countCopies = (text) => [...document.querySelectorAll(".child-prompt p")].filter((node) => node.textContent === text).length;
if (location.search === "?child") after(2400, () => {
	const text = "Continue";
	submitChild(text);
	const event = { kind: "prompt", id: 4, at: 4, text };
	window.__socket.onmessage({ data: JSON.stringify({ kind: "event", conversation: "child-1", event }) });
	copies.push(countCopies(text));
});
const step = (id) => {
	const event = { kind: "tool", id, tool: "Bash", input: { command: "ls" } };
	window.__socket.onmessage({ data: JSON.stringify({ kind: "event", conversation: "child-1", event }) });
	card.push(document.querySelector("details.child-prompt")?.open);
};
const tap = () => document.querySelector("details.child-prompt summary")?.click();
if (location.search === "?child") [() => step(2), tap, tap, () => step(3)].forEach((act, i) => after(1500 + i * 200, act));
// A request asked and then expired, as the hub tells it: its card is open, then closed with the reason
const expiry = [];
if (location.search === "?expired") {
	const tell = (id, kind, fields) => {
		const event = { id, kind, at: id, ...fields };
		window.__socket.onmessage({ data: JSON.stringify({ kind: "event", conversation: "c1", event }) });
	};
	const cards = () => [...document.querySelectorAll(".ask")].map(
		(node) => `${node.classList.contains("done") ? "done" : "open"} ${node.querySelector(".alert")?.textContent ?? ""}`.trim(),
	);
	after(1500, () => tell(4, "asked", { request: "r9", tool: "Bash", input: { command: "git push" } }));
	after(1900, () => expiry.push(cards()));
	after(2000, () => tell(5, "expired", { request: "r9" }));
	after(2400, () => expiry.push(cards()));
}
// Two accounts told by the runners, one of them clicked, then marked once the hub says it is the one picked
const preferred = [];
if (["?accounts", "?reset"].includes(location.search)) {
	const told = (picked) => ({ kind: "accounts", names: ["perso", "pro", "Pro"], preferred: picked,
		by_runner: { pc: ["perso", "pro"], server: ["Pro"] },
		labels: { perso: "Claude Pro", pro: "ChatGPT Plus", Pro: "ChatGPT Plus" } });
	const tell = (picked) => window.__socket.onmessage({ data: JSON.stringify(told(picked)) });
	const marked = () => [...document.querySelectorAll("#usage .preferred .account-name")].map((node) => node.textContent);
	after(1500, () => tell(""));
	after(1600, () => {
		for (const used of [{ five_hour: 0.25 }, { seven_day: 0.42 }]) {
			const now = Math.floor(Date.now() / 1000);
			const resets = { five_hour: now + 3600, seven_day: now + 144 * 3600 + 34 * 60 };
			if (location.search === "?reset" && used.five_hour) {
				used.five_hour = 1;
				resets.five_hour = Date.now() / 1000 + 1;
			}
			const event = { kind: "limits", account: "Pro", used, resets };
			window.__socket.onmessage({ data: JSON.stringify({ kind: "event", conversation: "c1", event }) });
		}
	});
	after(1700, () => [...document.querySelectorAll("#usage button")].find((node) => node.textContent === "ChatGPT Plus").click());
	after(1900, () => preferred.push(marked()));
	after(2000, () => tell("pro"));
	after(2200, () => preferred.push(marked()));
	after(2300, () => window.__socket.onmessage({ data: JSON.stringify({
		kind: "accounts", names: [], preferred: "pro", by_runner: {},
	}) }));
}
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
	after(1500, () => {
		box().value = "Ask to review the PR.";
		box().setSelectionRange(3, 3);
		before = box().offsetHeight;
		hold("pointerdown");
	});
	after(2000, () => hold("pointerup"));
	after(2500, () => Object.assign(dictated, {
		value: box().value, focused: document.activeElement === box(), grew: box().offsetHeight > before,
	}));
}
if (location.search === "?menu" || location.search === "?advisor") after(1000, () => {
	document.querySelector("#where .model-button").click();
});
if (location.search === "?advisor") after(1500, () => {
	const items = [...document.querySelectorAll("#where .advisors .menu-item")];
	items.find((item) => item.textContent === "Fable 5.2").click();
});
after(3000, () => {
	const report = document.createElement("pre");
	report.id = "report";
	const text = (id) => document.getElementById(id).innerText;
	report.textContent = JSON.stringify({
		errors: window.__errors, list: text("list"), children: text("children"), consumption: text("consumption-body"),
		matched: document.querySelector("#thread .match")?.dataset.event,
		voice: (window.__sent || []).filter((message) => message.kind === "voice"),
		banner: text("offline"), pairing: text("pairing-error"), card, copies, dictated, expiry,
		composer: ["composer", "attach"].map((id) => document.getElementById(id).hidden),
		placeholder: document.getElementById("text").placeholder,
		menu: {
			labels: [...document.querySelectorAll("#where .model-menu .menu-item")].map((item) => item.textContent),
			advisors: [...document.querySelectorAll("#where .advisors .menu-item")].map((item) => item.textContent),
		},
		sent: (window.__sent || []).filter((message) => ["prompt", "model"].includes(message.kind)),
		preferred, prefer: (window.__sent || []).filter((message) => message.kind === "prefer"),
		countdowns: [...document.querySelectorAll("#usage time[datetime]")].map((node) => node.textContent),
		pace: [...document.querySelectorAll("#usage .pace")].map((node) => [
			node.textContent, Math.round(100 * node.parentElement.style.getPropertyValue("--elapsed")),
		]),
		calls: [...document.querySelectorAll(".steps li code")].map((node) => node.textContent),
		meters: [...document.querySelectorAll("#usage .meter > span:last-child")].map((node) => node.textContent),
		rename: (window.__sent || []).filter((message) => message.kind === "name_machine"),
		pictured: [...document.querySelectorAll("details.child-prompt:has(.pictures)")].flatMap((node) => [
			node.querySelectorAll(".pictures > *").length,
			node.querySelector("p")?.textContent,
		]),
		faces:[...document.querySelectorAll("img[src]")].map(
			(image) => `${image.closest("dialog, .drawer, .empty, .from")?.className} ${image.src}`,
		),
	});
	document.body.append(report);
});
"""


# Functions
@pytest.fixture(scope="module")
def chrome(tmp_path_factory: pytest.TempPathFactory) -> Generator[Devtools]:
	""" The one headless Chrome of the module, each test opening a page of its own in it. """
	yield from launched(tmp_path_factory)


def report_of(chrome: Devtools, tmp_path: Path, query: str = "") -> JsonDict:
	""" What the page showed, in a browser that loaded it from a hub that holds a conversation and an agent's usage. """
	store = Store(tmp_path / "hub.db")
	with closing(store.db):
		store.save(Conversation(id="c1", title="Missions", session="s1"))
		used: JsonDict = {
			"agent": "a1", "session": "s1", "description": "Review", "model": "claude-opus-5-5", "turns": 3, "peak_context": 900,
			"input": 5, "output": 7, "cache_read": 100, "cache_write": 20, "at": time.time(),
		}
		store.set_agents(msgspec.convert([used], list[to_hub.Agent]))
		usage = store.usage(0)
	return shown(chrome, serve({
		"/api/usage": usage | {"days_shown": 7, "heavy_context": 100_000},
		**EVENTS,
	}, MOCK), query)


@pytest.mark.parametrize("rate", [1, 4], ids=["desktop", "phone"])
def test_a_long_conversation_keeps_its_messages_while_tools_run(chrome: Devtools, rate: int) -> None:
	mock = MOCK + """
	for (let i = 0; i < 100; i++) hello.conversations.push({ ...hello.conversations[0], id: "s" + i, child: i % 2 ? "done" : "" });
	"""
	server = serve({**EVENTS}, mock)
	with opened(chrome, server, touch=rate > 1) as page:
		if rate > 1:
			page.call("Emulation.setCPUThrottlingRate", {"rate": rate})
		loaded(page, f"http://127.0.0.1:{server.server_port}/?perf")
		result = page.run("""(async () => {
			const { state } = await import("/static/js/state.js");
			const { receive } = await import("/static/js/messages.js");
			const { open } = await import("/static/js/conversations.js");
			while (!state.conversations.has("c1")) await new Promise(resolve => setTimeout(resolve, 10));
			const thread = document.getElementById("thread");
			const tool = id => ({ kind: "tool", tool: "Read", input: { file_path: "file.py" }, id, at: id });
			state.events.set("c1", Array.from({ length: 1200 }, (_, i) => {
				const kind = i % 6 === 0 ? "prompt" : i % 6 === 5 ? "reply" : "tool";
				return kind === "tool" ? tool(i) : { kind, id: i, at: i, text: "Check **the project** for errors. ".repeat(5) };
			}));
			state.loaded.add("c1");
			const start = performance.now();
			await open("c1");
			const count = thread.querySelectorAll("*").length;
			const before = thread.scrollHeight;
			const first = thread.querySelector(".hers");
			const opened = performance.now();
			for (let i = 1200; i < 1210; i++) {
				receive({ kind: "event", conversation: "c1", event: tool(i) });
				void thread.scrollHeight;
			}
			return { count, open: opened - start, update: (performance.now() - opened) / 10,
				stable: first.isConnected, grew: thread.scrollHeight > before, errors: window.__errors };
		})()""")
		print(rate, result)
		assert isinstance(result, dict) and result["stable"] and result["grew"] and not result["errors"]
		if not page.touch:
			return

		page.frames()
		page.run("""void (window.scrolled = new Promise(done => {
			const thread = document.getElementById("thread");
			const bottom = thread.scrollTop;
			thread.addEventListener("scrollend", () => done(bottom - thread.scrollTop > 80), { once: true });
		}))""")
		for y in range(260, 601, 40):
			kind = "touchStart" if y == 260 else "touchMove"
			page.call("Input.dispatchTouchEvent", {"type": kind, "touchPoints": [{"x": 180, "y": y}]})
		page.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
		assert page.run("window.scrolled")
		position = page.run("document.getElementById('thread').scrollTop")

		page.press("document.getElementById('text')")
		page.type("Help")
		page.run("""window.__socket.onmessage({ data: JSON.stringify({
			kind: "event", conversation: "c1", event: { kind: "tool", id: 1210, tool: "Read", input: {} }
		}) })""")
		page.frames()
		assert page.run("document.activeElement.value === 'Help'")
		assert page.run("document.getElementById('thread').scrollTop") == position
		page.press("document.getElementById('menu')")
		assert page.run("document.getElementById('drawer').classList.contains('open') && !window.__errors.length")


def test_reply_pictures_open_in_thread_order_including_on_a_phone(chrome: Devtools) -> None:
	name = "a" * 32 + ".png"
	text = f"![Quiz](/api/images/{name})\n\n`![Example](/api/images/{name})`"
	events = [{"id": 1, "kind": "prompt", "text": "Show", "images": ["other.png"], "at": 1},
		{"id": 2, "kind": "reply", "text": text, "images": [name], "at": 2}]
	mock = MOCK + """
	const fetchPage = window.fetch;
	window.fetch = (url, options) => String(url).startsWith("/api/images/")
		? fetchPage("/static/icon-192.png") : fetchPage(url, options);
	"""
	server = serve({"/api/conversations/c1/events": events}, mock)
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


def test_search_opens_a_matching_reply_and_the_assistant_follows_the_selected_thread(chrome: Devtools) -> None:
	matches = [{"conversation": "c1", "id": 2, "excerpt": "Done."}]
	report = shown(chrome, serve({**EVENTS, "/api/search": matches}, MOCK), "?search")
	assert report["errors"] == []
	assert report["matched"] == "2"
	assert report["voice"] == [{"kind": "voice", "conversation": "c1"}, {"kind": "voice", "conversation": ""}]


def test_the_page_loads_lists_the_conversations_and_draws_the_consumption_page(chrome: Devtools, tmp_path: Path) -> None:
	report = report_of(chrome, tmp_path)
	assert report["errors"] == []
	assert "Missions" in report["list"]
	assert "SISTER SESSIONS" in report["children"]
	assert "claude-opus-5-5" in report["consumption"]
	assert report["banner"] == ""


def test_a_sister_session_takes_text_and_pictures_and_its_brief_stays_open_while_its_steps_arrive(
	chrome: Devtools, tmp_path: Path,
) -> None:
	report = report_of(chrome, tmp_path, "?child#conversation=child-1")
	assert report["errors"] == []
	assert report["card"] == [True, True]
	assert report["copies"] == [0, 1, 1]
	assert len(report["sent"]) == 1
	assert (report["composer"], report["placeholder"]) == ([False, False], "Write to the sister session")


def test_a_new_conversation_sends_the_picked_model_and_effort_with_its_first_prompt(chrome: Devtools, tmp_path: Path) -> None:
	report = report_of(chrome, tmp_path, "?new")
	assert report["errors"] == []
	assert report["sent"] == [{"kind": "prompt", "conversation": "", "text": "Salut", "images": [], "runner": "pc",
		"model": "haiku", "effort": "high", "advisor": ""}]


def test_an_existing_claude_conversation_can_pick_codex(chrome: Devtools) -> None:
	report = shown(chrome, serve({**EVENTS}, MOCK), "?switch#conversation=c1")
	assert report["errors"] == []
	assert report["sent"] == [
		{"kind": "model", "conversation": "c1", "autocompact": 0, "model": "gpt-6.3-astra", "reviewer": "", "advisor": ""},
	]


def test_the_model_menu_names_each_claude_version_and_offers_the_advisors(chrome: Devtools) -> None:
	report = shown(chrome, serve({**EVENTS}, MOCK), "?menu#conversation=c1")
	assert report["errors"] == []
	assert {"Claude · Opus 5.5", "Claude · Sonnet 5.5", "Claude · Fable 5.2", "Claude · Haiku 5.5"} <= set(report["menu"]["labels"])
	assert report["menu"]["advisors"] == ["None", "Opus 5.5", "Fable 5.2"]


def test_an_advisor_is_sent_alone_with_its_conversation(chrome: Devtools) -> None:
	report = shown(chrome, serve({**EVENTS}, MOCK), "?advisor#conversation=c1")
	assert report["errors"] == []
	assert report["sent"] == [{"kind": "model", "conversation": "c1", "advisor": "fable", "autocompact": 0}]


def test_a_chatgpt_prompt_keeps_auto_review_while_picking_the_model_and_effort(chrome: Devtools, tmp_path: Path) -> None:
	report = report_of(chrome, tmp_path, "?codex")
	assert report["errors"] == []
	assert report["sent"] == [{"kind": "prompt", "conversation": "", "text": "Salut", "images": [], "runner": "pc",
		"model": "gpt-6.3-astra", "effort": "high", "reviewer": "auto_review", "advisor": ""}]


def test_forgetting_a_disconnected_machine_clears_its_hub_name(chrome: Devtools, tmp_path: Path) -> None:
	report = report_of(chrome, tmp_path, "?forget")
	assert report["rename"] == [{"kind": "name_machine", "machine": "spare", "name": ""}]


def test_a_click_on_an_account_sends_the_new_conversations_there_and_marks_it_once_the_hub_agrees(
	chrome: Devtools, tmp_path: Path,
) -> None:
	report = report_of(chrome, tmp_path, "?accounts")
	assert report["errors"] == []
	assert report["prefer"] == [{"kind": "prefer", "account": "pro"}]
	assert report["preferred"] == [[], ["ChatGPT Plus"]]
	assert report["meters"] == ["?", "?", "25 %", "42 %"]
	assert report["countdowns"] == ["in 1h00", "in 6d 0h34"]
	assert report["pace"] == [["4/5h", 80], ["1/7d", 14]]


@pytest.mark.parametrize(("width", "height"), [(1440, 913), (320, 568)])
def test_expanded_sisters_leave_room_for_conversations_and_all_four_limits(chrome: Devtools, width: int, height: int) -> None:
	mock = MOCK + """
	localStorage.setItem("claire.children", "1");
	for (let i = 0; i < 20; i++) hello.conversations.push({ ...hello.conversations[1], id: "s" + i });
	hello.accounts.names = ["Pro", "Plus"];
	const now = Date.now() / 1000;
	const limits = { used: { five_hour: 0.6, seven_day: 0.73 }, resets: { five_hour: now + 15120, seven_day: now + 448200 } };
	hello.limits = { Pro: limits, Plus: limits };
	"""
	server = serve({**EVENTS}, mock)
	with opened(chrome, server) as page:
		page.call("Emulation.setDeviceMetricsOverride", {
			"width": width, "height": height, "deviceScaleFactor": 1, "mobile": width == 320,
		})
		loaded(page, f"http://127.0.0.1:{server.server_port}/")
		eventually(lambda: page.run("document.querySelectorAll('#children .child').length > 20"), "the expanded sister list")
		assert page.run("document.querySelectorAll('#usage .pace').length === 4")
		assert page.run("""(() => {
			const usage = document.getElementById("usage");
			return usage.scrollHeight === usage.clientHeight && usage.scrollWidth === usage.clientWidth;
		})()""")
		assert page.run("document.getElementById('list').clientHeight > document.getElementById('children').clientHeight")

		if width == 1440:
			x, y = page.middle("document.getElementById('child-grip')")
			for kind, offset in (("mousePressed", 0), ("mouseMoved", -80), ("mouseMoved", 40), ("mouseReleased", 40)):
				page.call("Input.dispatchMouseEvent", {"type": kind, "button": "left", "x": x, "y": y + offset})
				assert page.middle("document.getElementById('child-grip')")[1] == pytest.approx(y + offset, abs=1)


def test_codex_shows_the_call_and_shell_command_in_full(chrome: Devtools) -> None:
	source = "await run('git status')\n" * 20
	command = "powershell.exe -Command Get-Location"
	events = [
		{"id": 1, "at": 1, "kind": "tool", "tool": "exec", "input": {"command": source}},
		{"id": 2, "at": 2, "kind": "tool", "tool": "shell", "input": {"command": command}},
	]
	report = shown(chrome, serve({"/api/conversations/c1/events": events}, MOCK), "?calls#conversation=c1")
	assert report["calls"] == [f"exec · {source}", f"shell · {command}"]


def test_a_quota_resets_without_a_new_message_and_keeps_the_week(chrome: Devtools) -> None:
	report = shown(chrome, serve({**EVENTS}, MOCK), "?reset")
	assert report["errors"] == []
	assert report["meters"] == ["?", "?", "0 %", "42 %"]
	assert report["countdowns"] == ["in 6d 0h34"]
	assert report["pace"] == [["1/7d", 14]]


def test_a_picture_sent_to_a_sister_session_shows_as_a_thumbnail_in_place_of_its_path(chrome: Devtools, tmp_path: Path) -> None:
	report = report_of(chrome, tmp_path, "?pictured#conversation=child-1")
	assert report["errors"] == []
	assert report["copies"] == [1, 1]
	assert report["pictured"] == [1, "Regarde."]


def test_a_permission_request_that_expired_closes_its_card_and_tells_why(chrome: Devtools, tmp_path: Path) -> None:
	report = report_of(chrome, tmp_path, "?expired#conversation=c1")
	assert report["errors"] == []
	assert report["expiry"] == [["open"], ["done This request expired: nobody answered it in time."]]


def test_a_dictation_is_written_at_the_cursor_of_the_message_box_and_waits_to_be_sent(chrome: Devtools, tmp_path: Path) -> None:
	report = report_of(chrome, tmp_path, "?dictated")
	said = f"Stoupy{', then merge it into dev once every check passes' * 6}"
	assert report["dictated"] == {"value": f"Ask {said} to review the PR.", "focused": True, "grew": True}
	assert (report["errors"], report["sent"]) == ([], [])


@pytest.mark.parametrize(
	("query", "face"), [("?face", " data:image/png;base64,iVBORw0KGgo="), ("", "/static/icon-192.png")], ids=["sent", "none"],
)
def test_every_image_of_her_takes_the_face_the_pc_sent_else_her_icon(chrome: Devtools, tmp_path: Path, query: str, face: str) -> None:
	empty, written = report_of(chrome, tmp_path, query), report_of(chrome, tmp_path, f"{query}#conversation=c2")
	assert empty["errors"] == written["errors"] == []
	assert {image.rsplit(" ", 1)[0] for image in empty["faces"]} >= {"drawer", "empty", ""}
	assert {image.rsplit(" ", 1)[0] for image in written["faces"]} >= {"from"}
	assert all(image.endswith(face) for image in empty["faces"] + written["faces"])


def test_a_hub_that_stays_out_of_reach_is_told_on_the_page(chrome: Devtools, tmp_path: Path) -> None:
	report = report_of(chrome, tmp_path, "?unreachable")
	assert report["errors"] == []
	assert "unreachable" in report["banner"]


def test_a_refused_token_is_told_in_the_pairing_dialog(chrome: Devtools, tmp_path: Path) -> None:
	report = report_of(chrome, tmp_path, "?refused")
	assert report["errors"] == []
	assert "refused this device's token" in report["pairing"]


def answered_on_the_card(chrome: Devtools, tmp_path: Path, questions: list[JsonDict], steps: str) -> JsonDict:
	""" The labels of the choices the card of a call asking `questions` shows, and the verdicts sent once `steps` are done.
	A step touches a choice by its label, or `type:<question>:<text>` types into the field of a question from 0 and presses Enter. """
	return shown(chrome, serve({"/api/conversations/c1/events": [asked(questions)]}, QUESTIONS_MOCK), "?" + steps)


def test_a_touch_picks_an_option_and_send_sends_it(chrome: Devtools, tmp_path: Path) -> None:
	report = answered_on_the_card(chrome, tmp_path, [COLOR], "Send,Red,Blue,Send")
	assert report["errors"] == []
	assert report["shown"] == ["Red", "Blue", "...", "Chat about this", "Send"]
	verdict = {"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": True, "answers": {"Which color?": "Blue"}}
	assert report["verdicts"] == [verdict]


def test_chat_about_this_refuses_the_questions(chrome: Devtools, tmp_path: Path) -> None:
	report = answered_on_the_card(chrome, tmp_path, [COLOR], "Chat about this,Send")
	assert report["verdicts"] == [{"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": False}]


def test_several_questions_go_once_each_has_an_answer(chrome: Devtools, tmp_path: Path) -> None:
	report = answered_on_the_card(chrome, tmp_path, [CHECKS, COLOR], "Tests,type:0:Docs,Send,Red,Send")
	assert report["shown"] == ["Tests", "Lint", "...", "Red", "Blue", "...", "Chat about this", "Send"]
	assert report["verdicts"] == [{
		"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": True,
		"answers": {"Which checks?": "Tests, Docs", "Which color?": "Red"},
	}]

