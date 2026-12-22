// The hub as the phone's page sees it in the film: its socket and its API mocked, the scene picked by ?scene=list, asked or usage
const scene = new URLSearchParams(location.search).get("scene") || "list";
const now = Date.now() / 1000;
const row = (id, title, runner, ago) => ({ id, title, runner, account: "", updated: now - ago, cwd: "", session: `s-${id}`, child: "" });
const sister = (id, title, runner, ago, child) => ({ ...row(id, title, runner, ago), child });
const conversations = [
	row("c1", "Review PR #173", "server", 20),
	row("c2", "Translate the docs", "pc", 35),
	row("c3", "Refactor the parser", "pc", 50),
	row("c4", "Write the tests", "server", 65),
	row("c5", "Fix the export bug", "pc", 80),
	sister("s1", "Check the French wording", "pc", 15, "running"),
	sister("s2", "Profile the old parser", "server", 30, "running"),
	sister("s3", "Draft the changelog", "server", 400, "done"),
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
// Made-up tokens of a month, busier in the week than at the weekend
const month = Array.from({ length: 30 }, (_, index) => {
	const day = new Date(Date.now() - (29 - index) * 86400000);
	const busy = (day.getDay() % 6 ? 1 : 0.3) * (1.1 + Math.sin(index * 1.7) * 0.6 + index / 40);
	return { day: day.toLocaleDateString("en-CA"), input: 0, cache_read: Math.round(2.4e6 * busy), cache_write: Math.round(1.6e5 * busy) };
});
const spent = (input, cache_read, cache_write, cost) => ({ input, cache_read, cache_write, cost });
const usage = {
	total: { turns: 1284, output: 1.9e6, duration_ms: 51_600_000, ...spent(1.2e6, 8.2e7, 3.4e6, 71.4) },
	days: month, days_shown: 30, heavy_context: 150_000, conversations: [],
	models: [
		{ model: "opus", account: "", runner: "pc", ...spent(7e5, 5.1e7, 2.1e6, 52.3) },
		{ model: "sonnet", account: "", runner: "server", ...spent(4e5, 2.6e7, 1.1e6, 17.8) },
		{ model: "haiku", account: "", runner: "pc", ...spent(1e5, 5e6, 2e5, 1.3) },
	],
	agents: { total: { agents: 0 } },
};
const answers = { "/api/usage": usage, "/api/conversations/": [] };
const fetched = window.fetch;
window.fetch = (address, options) => {
	const path = new URL(address, location.href).pathname;
	const id = path.split("/")[3];
	const found = path.startsWith("/api/conversations/") ? events[id] || [] : Object.entries(answers).find(([key]) => path.startsWith(key))?.[1];
	return found === undefined ? fetched(address, options) : Promise.resolve(new Response(JSON.stringify(found)));
};
const hello = {
	kind: "hello", protocol: 1, runners: ["pc", "server"], voice: "c6", speech: false, matrix: null, busy: ["c1", "c2", "c3", "c5"],
	accounts: { names: [], preferred: "" }, limits: {}, queues: {}, late: [], appearance: { name: "Claire", face: "" }, machines: { pc: "PC", server: "Server" }, conversations,
};
localStorage.setItem("claire.token", "token");
localStorage.setItem("claire.lang", "en");
localStorage.setItem("claire.current", "c1");
// The sister sessions unfolded, and given the room for all three
localStorage.setItem("claire.children", "1");
localStorage.setItem("claire.childHeight", "270px");
window.WebSocket = class {
	static OPEN = 1;
	readyState = 1;
	// The scene opens once the page has read the hello, which would otherwise bring the conversation back over it
	constructor() {
		setTimeout(() => {
			this.onmessage({ data: JSON.stringify(hello) });
			setTimeout(open, 300);
		}, 20);
	}
	send() {}
	close() {}
};
function open() {
	if (scene === "list") document.getElementById("menu").click();
	if (scene === "usage") document.getElementById("open-consumption").click();
	setTimeout(() => { window.__ready = true; }, 900);
}
