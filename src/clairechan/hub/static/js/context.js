// @ts-check

import { CONTEXT_KEY, save, state } from "./state.js";
import { $, element } from "./dom.js";
import { LANG, LOCALE, TEXT, t } from "./i18n.js";
import { send } from "./hub.js";
import { compact } from "./usage.js";
import { notice } from "./thread.js";

// Context: what fills the open conversation's context, beside it while its panel is open, asked again of its session as it opens

// Beside the conversation the panel is open until its person closes it, elsewhere it covers the conversation and waits to be opened
export const ROOMY = window.matchMedia("(min-width: 1101px)");
export const contextOpen = () => Boolean(state.current) && (state.contextChoice[state.current] ?? ROOMY.matches);

export function placeContext() {
	const shown = contextOpen();
	$("context").hidden = !shown || Boolean(state.page);
	$("toggle-context").setAttribute("aria-pressed", String(shown));
}

// Opens or closes the open conversation's panel, which each conversation remembers on this device
export function toggleContext() {
	if (!state.current) return;
	state.contextChoice[state.current] = !contextOpen();
	save(CONTEXT_KEY, JSON.stringify(state.contextChoice));
	placeContext();
	if (contextOpen()) refreshContext();
}

const CATEGORY_COLORS = {
	messages: "#5b8def", system_tools: "#e8743b", memory_files: "#3fb27f", skills: "#d9a929", mcp_tools: "#33b5c9",
	system_prompt: "#9d8cf0", mcp_instructions: "#c46fd6", custom_agents: "#e0607e", since_last_update: "#a77bff",
};
// The rows in the order of Claude's own panel, a category it does not know of going after the others it counts as used
const CATEGORY_ORDER = [
	"messages", "system_tools", "memory_files", "skills", "mcp_tools", "system_prompt", "mcp_instructions", "custom_agents",
	"since_last_update", "autocompact_buffer", "compact_buffer", "free_space", "mcp_tools_deferred", "system_tools_deferred",
];
const rank = (row) => (CATEGORY_ORDER.includes(row.id) ? CATEGORY_ORDER.indexOf(row.id) : row.kind === "used" ? 7.5 : 99);
const categoryName = (row) => TEXT[LANG][`category_${row.id}`] ?? row.name;
const percents = new Intl.NumberFormat(LOCALE, { style: "percent", minimumFractionDigits: 1, maximumFractionDigits: 1 });
const share = (tokens, total) => percents.format(tokens / Math.max(1, total));

export function refreshContext() {
	renderContext();
	send({ kind: "context", conversation: state.current });
}

function contextRow(row, total) {
	const line = element("div", "context-row");
	const swatch = element("span", "swatch");
	swatch.style.background = CATEGORY_COLORS[row.id] || "var(--muted)";
	// A deferred row stays out of the window: a short line stands for its share
	const shown = row.kind === "deferred" ? element("span", "context-share none") : element("span", "context-share", share(row.tokens, total));
	line.append(swatch, element("span", "", categoryName(row)), element("span", "context-value", compact.format(row.tokens)), shown);
	return line;
}

// A count that unfolds into the names it counts
function contextCount(label, names) {
	const line = element("details", "context-count");
	const summary = element("summary");
	summary.append(element("span", "", label), element("span", "context-value", String(names.length)));
	line.append(summary, ...names.map((name) => element("div", "context-name", name)));
	return line;
}

// In the order of Claude's own panel and adding up to what is used: the gain since the measure before is taken out of the messages
function contextRows(known) {
	const messages = known.categories.find((row) => row.id === "messages");
	const since = Math.max(0, Math.min(known.added, messages?.tokens ?? 0));
	const rows = known.categories.map((row) => (row === messages ? { ...row, tokens: row.tokens - since } : row));
	if (since) rows.push({ id: "since_last_update", name: "Since last update", tokens: since, kind: "used" });
	return rows.sort((a, b) => rank(a) - rank(b));
}

export function renderContext() {
	const body = $("context-body");
	const known = state.contexts[state.current];
	if (!known) {
		body.replaceChildren(element("div", "empty-note", t("contextWaiting")), compactButton());
		return;
	}
	const rows = contextRows(known);
	const stack = element("div", "stack");
	for (const row of rows.filter((category) => category.kind === "used")) {
		const part = element("div");
		part.style.width = `${(100 * row.tokens) / Math.max(1, known.window)}%`;
		part.style.background = CATEGORY_COLORS[row.id] || "var(--muted)";
		part.title = `${categoryName(row)} ${compact.format(row.tokens)}`;
		stack.append(part);
	}
	const total = element("div", "context-total");
	total.title = known.estimated ? `${known.model} (${t("contextEstimated")})` : known.model;
	const percent = Math.round((100 * known.used) / Math.max(1, known.window));
	total.append(element("span", "", t("contextUsed", percent)), element("span", "context-value", `${compact.format(known.used)} / ${compact.format(known.window)}`));
	body.replaceChildren(
		total, stack, ...rows.map((row) => contextRow(row, known.window)),
		...[[t("mcpToolsLoaded"), known.mcp_tools], [t("customAgents"), known.agents], [t("mcpToolsDeferred"), known.mcp_deferred]]
			.filter(([, names]) => names.length).map(([label, names]) => contextCount(label, names)),
		compactButton(),
	);
}

// A `/compact` sent as a prompt, which every engine and a sister session's terminal take as the command
function compactButton() {
	const button = element("button", "context-compact", t("compactConversation"));
	button.onclick = () => {
		if (!window.confirm(t("compactConfirm"))) return;
		if (!send({ kind: "prompt", conversation: state.current, text: "/compact" })) notice(t("noConnection"));
	};
	return button;
}
