// @ts-check

import { state, unfolded } from "./state.js";
import { element } from "./dom.js";
import { LANG, stamp, t } from "./i18n.js";
import { picture } from "./attachments.js";
import { rich } from "./markdown.js";

// What a tool works on, in a few words
export function summary(input) {
	const value = input?.command ?? input?.file_path ?? input?.pattern ?? input?.url ?? input?.description;
	return value ? String(value) : JSON.stringify(input ?? {}).slice(0, 160);
}

const fileName = (path) => String(path || "").split(/[\\/]/).pop();

// The site of an address, or the address itself when it is relative or not one
function site(url) {
	try { return new URL(url).host || String(url); } catch { return String(url || ""); }
}

// A tool call as a sentence: the description Claude gives a command, or what the tool does and on what
export function describe(tool, input = {}) {
	switch (tool) {
		case "exec":
			return t("codexCall");
		case "shell":
		case "Bash":
		case "PowerShell":
			return input.description || t("runCommand", input.command || "");
		case "Read":
			return t("read", fileName(input.file_path));
		case "Write":
			return t("write", fileName(input.file_path));
		case "Edit":
		case "MultiEdit":
		case "NotebookEdit":
			return t("edit", fileName(input.file_path || input.notebook_path));
		case "Grep":
			return t("grep", input.pattern || "");
		case "Glob":
			return t("glob", input.pattern || "");
		case "WebFetch":
			return t("webFetch", site(input.url));
		case "WebSearch":
			return t("webSearch", input.query || "");
		case "Agent":
		case "Task":
			return t("agent", input.description || "");
		case "TodoWrite":
			return t("todo");
		case "ToolSearch":
			return t("loadTools");
		default: {
			const [, server, name] = tool.match(/^mcp__(.+?)__(.+)$/) || [];
			if (server === "clairechan") return t("claireAction", name.replaceAll("_", " "));
			return server ? t("tool", server, name.replaceAll("_", " ")) : tool;
		}
	}
}

// What a tool call does, so that a run of calls reads as one line: its kind, and the file or tool it names
export function kindOf(tool, input = {}) {
	switch (tool) {
		case "shell":
		case "Bash":
		case "PowerShell":
			return ["commands"];
		case "Read":
			return ["read", fileName(input.file_path)];
		case "Write":
		case "Edit":
		case "MultiEdit":
		case "NotebookEdit":
			return ["edited", fileName(input.file_path || input.notebook_path)];
		case "Grep":
		case "Glob":
			return ["searched"];
		case "WebFetch":
		case "WebSearch":
			return ["web"];
		case "Agent":
		case "Task":
			return ["agents"];
		default:
			return ["used", (tool.match(/^mcp__(.+?)__/) || [])[1] || tool];
	}
}

const RECAP = {
	commands: (count) => (count > 1 ? t("ranCommands", count) : t("ranCommand")),
	read: (count, names) => (names.size > 1 ? t("readFiles", names.size) : t("readFile", [...names][0])),
	edited: (count, names) => (names.size > 1 ? t("editedFiles", names.size) : t("editedFile", [...names][0])),
	searched: (count) => (count > 1 ? t("searched", count) : t("searchedOnce")),
	web: (count) => (count > 1 ? t("web", count) : t("webOnce")),
	agents: (count) => (count > 1 ? t("ranAgents", count) : t("ranAgent")),
	used: (count, names) => (count > 1 ? t("usedTimes", [...names][0], count) : t("used", [...names][0])),
};

// A run of steps in one line, by kind in the order its calls came: "Thought, ran 4 commands, read server.py, used clairechan 2 times"
function recap(steps) {
	const kinds = new Map();
	const tools = steps.filter((step) => step.kind !== "thought");
	const actions = tools.filter((tool) => tool.tool !== "exec");
	for (const tool of actions.length ? actions : tools) {
		const [kind, name] = kindOf(tool.tool, tool.input);
		const key = kind === "used" ? `used:${name}` : kind;
		const entry = kinds.get(key) || { kind, count: 0, names: new Set() };
		entry.count += 1;
		entry.names.add(name);
		kinds.set(key, entry);
	}
	const parts = [...kinds.values()].map(({ kind, count, names }) => RECAP[kind](count, names));
	const line = (tools.length < steps.length ? [t("thought"), ...parts] : parts).join(", ");
	return LANG === "en" ? `${line.charAt(0).toUpperCase()}${line.slice(1)}` : line;
}

// A run of tool calls and of the reasoning between them, in one line of what it did with the pictures they returned,
// unfolded on a tap into each one. The run of a turn still going shows the one it is on
export function steps(tools, results, live) {
	const group = element("details", live ? "steps live" : "steps");
	const key = `${state.current}:${tools[0].id}`;
	group.open = unfolded.get(key);
	const outcomes = tools.map((tool) => (tool.use ? results.get(tool.use) : undefined));
	const failed = outcomes.filter((result) => result?.failed).length;
	const last = tools.at(-1);
	const head = element("summary");
	head.append(element("span", "step-text", live ? doing(last) : recap(tools)));
	if (failed) head.append(element("span", "step-failed", t("failedCount", failed)));
	head.append(lines(tools), thumbnails(outcomes.flatMap((result) => result?.images || [])), stamp(last.at));
	group.append(head);
	const fill = () => {
		if (!group.open || group.querySelector("ol")) return;
		const list = element("ol");
		tools.forEach((tool, index) => list.append(step(tool, outcomes[index])));
		group.append(list);
	};
	// Already unfolded, it takes its height before the thread scrolls to its end, which `toggle` would tell too late
	fill();
	group.ontoggle = () => {
		unfolded.set(key, group.open);
		fill();
	};
	return group;
}

const doing = (step) => (step.kind === "thought" ? t("progressThinking") : describe(step.tool, step.input));

function step(tool, result) {
	const item = element("li");
	const line = element("div", "step-line");
	if (tool.kind === "thought") {
		line.append(element("span", "step-text", t("thought")), stamp(tool.at));
		item.append(line, rich(element("div", "thought"), tool.text));
		return item;
	}
	line.append(element("span", "step-text", describe(tool.tool, tool.input)));
	if (result?.failed) line.append(element("span", "step-failed", t("toolFailed")));
	line.append(lines([tool]), thumbnails(result?.images || []), stamp(tool.at));
	const command = ["exec", "shell", "Read", "Grep"].includes(tool.tool) && tool.input?.command;
	item.append(line, command
		? element("code", "step-source", `${tool.tool} · ${command}`)
		: element("code", "", `${tool.tool} · ${summary(tool.input)}`.slice(0, 200)));
	if (result?.text) item.append(element("pre", "step-error", result.text));
	return item;
}

// The lines the calls added to and removed from the files they wrote, as their diff counts them
function lines(tools) {
	const added = tools.reduce((sum, tool) => sum + (tool.added ?? 0), 0);
	const removed = tools.reduce((sum, tool) => sum + (tool.removed ?? 0), 0);
	const counts = element("span", "step-lines");
	if (added) counts.append(element("span", "added", `+${added}`));
	if (removed) counts.append(element("span", "removed", `-${removed}`));
	return counts;
}

const THUMBNAILS = 3;
function thumbnails(names) {
	const row = element("span", "thumbs");
	row.append(...names.slice(0, THUMBNAILS).map((name) => picture(name, t("toolImage"))));
	if (names.length > THUMBNAILS) row.append(element("span", "more", `+${names.length - THUMBNAILS}`));
	return row;
}
