// The hub as the phone's page sees it in the demo video: its socket and its API mocked, one scene per address
const scene = new URLSearchParams(location.search).get("scene") || "list";
const now = Date.now() / 1000;
const row = (id, title, runner, ago, child = "") => ({ id, title, runner, account: "", updated: now - ago, cwd: "", session: `s-${id}`, child });
const conversations = [
	row("c1", "Fix the export crash", "pc", 30),
	row("c2", "Release notes for 2.0", "server", 50),
	row("c3", "Plan of the trip to Japan", "pc", 70),
	row("c4", "Weekly grocery list", "server", 2 * 86400),
	row("c5", "Why is the NAS so slow?", "server", 4 * 86400),
	row("k1", "Test the new level in game", "pc", 90, "running"),
];
const steps = (list) => list.map((event, index) => ({ id: index + 1, at: now - 30 * (list.length - index), ...event }));
const thread = [
	{ kind: "prompt", text: "Write the release notes of 2.0 from the commits and the closed issues." },
	{ kind: "tool", tool: "Bash", input: { command: "git log --oneline v1.9..HEAD", description: "List the commits since 1.9" }, use: "u1" },
	{ kind: "result", use: "u1" },
	{ kind: "said", text: "42 commits. I need the closed issues too." },
];
const asked = { kind: "asked", request: "r1", tool: "WebFetch", input: { url: "https://github.com/you/app/issues?q=is:closed" }, detail: {
	tool: "Fetch a page", subtitle: "Read the issues closed since 1.9",
	fields: [{ label: "URL", preview: "github.com/you/app/issues?q=is:closed", code: true }],
} };
const answered = [
	{ kind: "tool", tool: "WebFetch", input: { url: "https://github.com/you/app/issues?q=is:closed" }, use: "u2" },
	{ kind: "result", use: "u2" },
	{ kind: "reply", text: "The notes are in `CHANGELOG.md`:\n\n- **Dark mode**, and a faster export\n- 17 bugs fixed, 3 of them crashes\n- Python 3.14 required" },
];
const events = { c2: steps(scene === "allowed" ? [...thread, ...answered] : [...thread, asked]) };
const usage = {
	total: { turns: 412, cost: 187.42, duration_ms: 9_400_000, input: 40_000, cache_read: 52_000_000, cache_write: 2_100_000, output: 980_000 },
	conversations: [
		{ id: "c1", title: "Fix the export crash", turns: 48, cost: 41.2, context: 82_000 },
		{ id: "c2", title: "Release notes for 2.0", turns: 31, cost: 22.9, context: 64_000 },
		{ id: "c3", title: "Plan of the trip to Japan", turns: 26, cost: 18.4, context: 158_000 },
	],
	models: [
		{ model: "claude-opus-5-5", account: "personal", runner: "pc", cost: 160.2 },
		{ model: "claude-sonnet-5-5", account: "personal", runner: "server", cost: 27.2 },
	],
	agents: { total: { agents: 23, turns: 310, peak_context: 140_000, input: 1, cache_read: 9_000_000, cache_write: 300_000, output: 120_000 },
		models: [{ model: "claude-sonnet-5-5", agents: 18, turns: 250, peak_context: 90_000 }], conversations: [] },
	days: Array.from({ length: 30 }, (_, index) => ({
		day: new Date((now - index * 86400) * 1000).toISOString().slice(0, 10),
		input: 0, cache_read: (index * 37 % 11 + 2) * 900_000, cache_write: 0,
	})),
	days_shown: 30,
	heavy_context: 150_000,
};
const tokens = { input: 4000, cache_read: 3_200_000, cache_write: 140_000, output: 52_000 };
for (const listing of [usage.conversations, usage.models]) for (const item of listing) Object.assign(item, tokens);
usage.agents.days = usage.days.slice(0, 12);
const answers = { "/api/usage": usage, "/api/conversations/": [] };
const fetched = window.fetch;
window.fetch = (address, options) => {
	const path = new URL(address, location.href).pathname;
	const id = path.split("/")[3];
	const found = path.startsWith("/api/conversations/") ? events[id] || [] : Object.entries(answers).find(([key]) => path.startsWith(key))?.[1];
	return found === undefined ? fetched(address, options) : Promise.resolve(new Response(JSON.stringify(found)));
};
const hello = {
	kind: "hello", protocol: 1, runners: ["pc", "server"], voice: "c1", speech: false, matrix: null, busy: scene === "allowed" ? ["c1"] : ["c1", "c2"],
	limits: { personal: { used: { five_hour: 0.42, seven_day: 0.68 } }, work: { used: { five_hour: 0.08, seven_day: 0.21 } } },
	queues: {}, late: [], appearance: { name: "Claire", face: "" }, machines: { pc: "PC", server: "Server" }, conversations,
};
localStorage.setItem("claire.token", "token");
localStorage.setItem("claire.lang", "en");
localStorage.setItem("claire.current", "c2");
window.WebSocket = class {
	static OPEN = 1;
	readyState = 1;
	constructor() {
		setTimeout(() => this.onmessage({ data: JSON.stringify(hello) }), 20);
	}
	send() {}
	close() {}
};
addEventListener("load", () => setTimeout(() => {
	if (scene === "list") document.getElementById("menu").click();
	if (scene === "usage") document.getElementById("open-consumption").click();
	setTimeout(() => { window.__ready = true; }, 900);
}, 300));
