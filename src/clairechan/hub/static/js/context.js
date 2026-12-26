// @ts-check

import { CONTEXT_KEY, save, state } from "./state.js";
import { $, element } from "./dom.js";
import { isChild, prompt } from "./conversations.js";
import { confirmAction } from "./dialog.js";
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

// The ring of the header's button fills as the open conversation's context did at its last measure or at the end of its last turn
export function renderGauge() {
	const known = state.contexts[state.current];
	const percent = known ? Math.round((100 * known.used) / Math.max(1, known.window)) : 0;
	const button = $("toggle-context");
	button.querySelector(".gauge-fill").setAttribute("stroke-dasharray", `${Math.min(100, percent)} 100`);
	button.querySelector(".gauge").classList.toggle("full", percent >= 80);
	button.title = known ? `${t("context")}: ${t("contextUsed", percent)}` : t("context");
	button.ariaLabel = button.title;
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

const askContext = () => send({ kind: "context", conversation: state.current });

export function refreshContext() {
	renderContext();
	askContext();
}

const FOLLOW_MS = 60_000;
let missed = false;

// The open panel follows its conversation at the end of each turn and during a long one, a sister session's only as it opens.
// Nothing is measured while nobody looks: each measure starts a process that reads the whole conversation on its machine.
export function followContext() {
	missed = document.hidden;
	if (!missed && contextOpen() && !isChild(state.current)) askContext();
}
setInterval(() => { if (state.busy.has(state.current)) followContext(); }, FOLLOW_MS);
document.addEventListener("visibilitychange", () => { if (missed) followContext(); });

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
	const actions = element("div", "context-actions");
	actions.append(
		commandButton("compactConversation", t("compactConfirm"), () => prompt("/compact", [])),
		commandButton("clearConversation", t("clearConfirm"), (conversation) => {
			if (!send({ kind: "prompt", conversation, text: "/clear" })) notice(t("noConnection"));
		}),
	);
	if (!known) {
		body.replaceChildren(element("div", "empty-note", t("contextWaiting")), actions);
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
		total, stack, ...autoCompactRow(known.window), ...rows.map((row) => contextRow(row, known.window)),
		...[[t("mcpToolsLoaded"), known.mcp_tools], [t("customAgents"), known.agents], [t("mcpToolsDeferred"), known.mcp_deferred]]
			.filter(([, names]) => names.length).map(([label, names]) => contextCount(label, names)),
		actions,
	);
}

export const COMPACT_PRESETS = [[0, ""], [1_000_000, "1M"], [500_000, "500K"], [400_000, "400K"], [300_000, "300K"], [200_000, "200K"]];
const COMPACT_MINIMUM_THOUSANDS = 100;
const COMPACT_MAXIMUM_THOUSANDS = 1000;

// The window at which the open conversation compacts by itself, a choice only a session of the PC takes:
// a conversation at its next message, a sister session by restarting at once, which it is asked about first
function autoCompactRow(measured) {
	const conversation = state.conversations.get(state.current);
	const child = Boolean(conversation?.child);
	if (!conversation || (conversation.runner !== "pc" && !child)) return [];
	// A sister session was started with a size of its own, which its panel measures, and has no automatic one
	const current = conversation.autocompact || (child ? measured : 0);
	const choose = async (autocompact) => {
		if (child && !await confirmAction(t("restartSisterConfirm"), "restartSister")) return renderContext();
		const { id, model = "", effort = "", reviewer = "" } = conversation;
		if (!send({ kind: "model", conversation: id, model, effort, reviewer, autocompact })) notice(t("noConnection"));
	};
	const offered = child ? COMPACT_PRESETS.filter(([value]) => value) : COMPACT_PRESETS;
	const presets = offered.some(([value]) => value === current) ? offered : [...offered, [current, `${current / 1000}K`]];
	const select = element("select", "autocompact");
	select.ariaLabel = t("autoCompactAt");
	for (const [value, label] of presets) select.append(new Option(label || t("autoCompactAuto"), String(value)));
	select.value = String(current);
	select.onchange = () => choose(Number(select.value));
	const field = element("input", "autocompact");
	field.type = "number";
	field.min = String(COMPACT_MINIMUM_THOUSANDS);
	field.max = String(COMPACT_MAXIMUM_THOUSANDS);
	field.placeholder = "K";
	field.ariaLabel = field.title = t("autoCompactCustom");
	field.onchange = () => {
		const thousands = field.valueAsNumber;
		if (thousands >= COMPACT_MINIMUM_THOUSANDS && thousands <= COMPACT_MAXIMUM_THOUSANDS) choose(Math.round(thousands * 1000));
		else field.value = "";
	};
	const line = element("div", "context-autocompact");
	line.append(element("span", "", t("autoCompactAt")), select, field);
	return [line, element("p", "menu-hint", `${t(child ? "autoCompactSisterHint" : "autoCompactHint")} ${t("autoCompactPrice")}`)];
}

// A command sent as a prompt: every engine takes `/compact` as it is, and the hub takes `/clear` before any engine does
function commandButton(action, confirmation, run) {
	const button = element("button", "context-action", t(action));
	button.onclick = async () => {
		const conversation = state.current;
		if (await confirmAction(confirmation, action) && conversation === state.current) run(conversation);
	};
	return button;
}
