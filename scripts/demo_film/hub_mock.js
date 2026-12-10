// The hub as the phone's page sees it in the film: its socket and its API mocked, the scene picked by ?scene=list or ?scene=asked
const scene = new URLSearchParams(location.search).get("scene") || "list";
const now = Date.now() / 1000;
const row = (id, title, runner, ago) => ({ id, title, runner, account: "", updated: now - ago, cwd: "", session: `s-${id}`, child: "" });
const conversations = [
	row("c1", "Review PR #173", "server", 20),
	row("c2", "Translate the docs to French", "pc", 35),
	row("c3", "Refactor the parser", "pc", 50),
	row("c4", "Write the tests of the export", "server", 65),
	row("c5", "Render the demo video", "pc", 80),
	row("c6", "Fix the export bug", "pc", 3 * 3600),
	row("c7", "Plan of the trip to Japan", "server", 2 * 86400),
];
const steps = (list) => list.map((event, index) => ({ id: index + 1, at: now - 25 * (list.length - index), ...event }));
const thread = [
	{ kind: "prompt", text: "Review PR #173 and merge it if the tests pass." },
	{ kind: "tool", tool: "Bash", input: { command: "gh pr diff 173", description: "Read the changes of PR #173" }, use: "u1" },
	{ kind: "result", use: "u1" },
	{ kind: "tool", tool: "Bash", input: { command: "uv run pytest", description: "Run the tests" }, use: "u2" },
	{ kind: "result", use: "u2" },
	{ kind: "said", text: "3 files changed, 128 tests pass. The parser change looks right." },
	{ kind: "asked", request: "r1", tool: "Bash", input: { command: "gh pr merge 173 --squash" }, detail: {
		tool: "Run a command", subtitle: "Merge PR #173 into main",
		fields: [{ label: "Command", preview: "gh pr merge 173 --squash", code: true }],
	} },
];
const events = { c1: steps(thread) };
const answers = { "/api/usage": {}, "/api/conversations/": [] };
const fetched = window.fetch;
window.fetch = (address, options) => {
	const path = new URL(address, location.href).pathname;
	const id = path.split("/")[3];
	const found = path.startsWith("/api/conversations/") ? events[id] || [] : Object.entries(answers).find(([key]) => path.startsWith(key))?.[1];
	return found === undefined ? fetched(address, options) : Promise.resolve(new Response(JSON.stringify(found)));
};
const hello = {
	kind: "hello", protocol: 1, runners: ["pc", "server"], voice: "c6", speech: false, matrix: null, busy: ["c1", "c2", "c3", "c5"],
	limits: {}, queues: {}, late: [], appearance: { name: "Claire", face: "" }, machines: { pc: "PC", server: "Server" }, conversations,
};
localStorage.setItem("claire.token", "token");
localStorage.setItem("claire.lang", "en");
localStorage.setItem("claire.current", "c1");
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
	setTimeout(() => { window.__ready = true; }, 900);
}, 300));
