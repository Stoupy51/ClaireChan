// @ts-check

import { LIMITS_KEY, save, state } from "./state.js";
import { $, element } from "./dom.js";
import { LOCALE, t } from "./i18n.js";
import { api, reason, send } from "./hub.js";
import { notice } from "./thread.js";
import { machineName } from "./machines.js";
import { open, showPage } from "./conversations.js";

// Consumption

export const compact = new Intl.NumberFormat(LOCALE, { notation: "compact", maximumFractionDigits: 1 });
const dollars = new Intl.NumberFormat(LOCALE, { style: "currency", currency: "USD", maximumFractionDigits: 2 });
const read = (row) => row.input + row.cache_read + row.cache_write;

function duration(ms) {
	const minutes = Math.round(ms / 60000);
	if (minutes < 60) return `${minutes} min`;
	const hours = Math.floor(minutes / 60);
	const days = hours >= 24 ? t("shortDays", Math.floor(hours / 24)) + " " : "";
	return `${days}${hours % 24}h${String(minutes % 60).padStart(2, "0")}`;
}

export async function showConsumption() {
	showPage("consumption");
	const days = Number(/** @type {HTMLSelectElement} */ ($("usage-span")).value);
	const body = $("consumption-body");
	try {
		renderConsumption(await (await api(`/api/usage?days=${days}`)).json());
	} catch (error) {
		body.replaceChildren(element("div", "alert", t("usageFailed", reason(error))));
	}
}

function card(heading, ...children) {
	const section = element("section", "card");
	section.append(element("h3", "", heading), ...children);
	return section;
}

function figure(label, value, note) {
	const row = element("div", "figure");
	row.append(element("span", "", label), element("strong", "", value));
	if (note) row.title = note;
	return row;
}

const dayName = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });

// A column per day of the last `span`, days without use included, the hovered one saying its tokens read
function dayChart(rows, span) {
	const used = new Map(rows.map((row) => [row.day, read(row)]));
	const noon = new Date();
	noon.setHours(12, 0, 0, 0);
	const days = Array.from({ length: span }, (_, index) => new Date(noon.getTime() - (span - 1 - index) * 86400000).toLocaleDateString("en-CA"));
	const top = Math.max(1, ...used.values());
	const columns = element("div", "day-columns");
	columns.append(...days.map((iso) => {
		const column = element("div", "day-column");
		const fill = element("div", "fill");
		fill.style.height = `${(100 * (used.get(iso) ?? 0)) / top}%`;
		column.title = `${dayName(iso)} · ${compact.format(used.get(iso) ?? 0)}`;
		column.append(fill);
		return column;
	}));
	const axis = element("div", "day-axis");
	axis.append(element("span", "", dayName(days[0])), element("span", "", dayName(days.at(-1))));
	const peak = rows.reduce((best, row) => (read(row) > read(best) ? row : best), rows[0]);
	return [columns, axis, element("p", "card-note", t("peakDay", compact.format(read(peak)), dayName(peak.day)))];
}

// The totals first, then the days, then the detail, so that the longest cards never push the totals down
function renderConsumption(data) {
	const parts = [
		data.total.turns > 0 && turnCards(data),
		data.agents.total.agents > 0 && agentCards(data.agents, data.days_shown),
	].filter(Boolean);
	$("consumption-body").replaceChildren(
		...["totals", "days", "details"].flatMap((kind) => parts.flatMap((part) => part[kind])),
		...(parts.length ? [] : [element("div", "empty-note", t("noUsage"))]),
	);
}

function turnCards(data) {
	const total = data.total;
	const heavy = (row) => row.context > data.heavy_context;
	const conversations = data.conversations.map((row) => {
		const line = element("div", `usage-row${heavy(row) ? " heavy" : ""}`);
		const name = element("button", "usage-name", row.title || t("removedConversation"));
		name.type = "button";
		if (state.conversations.has(row.id)) name.onclick = () => open(row.id);
		else name.disabled = true;
		const context = `${t("context")} ${compact.format(row.context)}${heavy(row) ? ` · ${t("heavy")}` : ""}`;
		const details = `${row.turns} ${t("turns").toLowerCase()} · ${compact.format(read(row))} ${t("tokensRead").toLowerCase()} · ${dollars.format(row.cost)}`;
		line.append(name, element("span", "usage-details", details), element("span", "usage-context", context));
		return line;
	});
	const models = data.models.map((row) => figure(
		[row.model || "?", row.account, machineName(row.runner)].filter(Boolean).join(" · "),
		`${compact.format(read(row))} · ${dollars.format(row.cost)}`,
	));
	return {
		totals: [card(t("inAll"),
			figure(t("turns"), String(total.turns)),
			figure(t("tokensRead"), compact.format(read(total))),
			figure(t("readFromCache"), `${Math.round((100 * total.cache_read) / Math.max(1, read(total)))} %`),
			figure(t("tokensWritten"), compact.format(total.output)),
			figure(t("apiCost"), dollars.format(total.cost), t("apiCostNote")),
			figure(t("workTime"), duration(total.duration_ms)),
			element("p", "card-note", t("apiCostNote")),
		), card(t("byModel"), ...models)],
		days: [card(t("byDay"), ...dayChart(data.days, data.days_shown))],
		details: [card(t("byConversation"), ...conversations, element("p", "card-note", t("heavyNote", compact.format(data.heavy_context))))],
	};
}

// A table of numbers, its first column naming the row, which scrolls sideways where the screen is narrow
function dataTable(heads, rows) {
	const line = (tag, cells) => {
		const row = element("tr");
		row.append(...cells.map((cell) => (cell instanceof Node ? cell : element(tag, "", String(cell)))));
		return row;
	};
	const head = element("thead");
	head.append(line("th", heads));
	const body = element("tbody");
	body.append(...rows.map((cells) => line("td", cells)));
	const grid = element("table", "data-table");
	grid.append(head, body);
	const wrap = element("div", "table-wrap");
	wrap.append(grid);
	return wrap;
}

function agentCards(agents, span) {
	const total = agents.total;
	const heads = [t("agentCount"), t("turns"), t("largestContext"), t("tokensRead"), t("tokensWritten")];
	const columns = (row) => [row.agents, row.turns, compact.format(row.peak_context), compact.format(read(row)), compact.format(row.output)];
	const conversations = agents.conversations.map((row) => {
		const link = element("button", "usage-name", row.title || (row.session ? row.session.slice(0, 8) : t("earlierAgents")));
		link.type = "button";
		if (row.id && state.conversations.has(row.id)) link.onclick = () => open(row.id);
		else link.disabled = true;
		const name = element("td");
		name.append(link);
		return [name, ...columns(row)];
	});
	return {
		totals: [card(t("backgroundAgents"),
			figure(t("agentCount"), String(total.agents)),
			figure(t("turns"), String(total.turns)),
			figure(t("largestContext"), compact.format(total.peak_context)),
			figure(t("tokensRead"), compact.format(read(total))),
			figure(t("readFromCache"), `${Math.round((100 * total.cache_read) / Math.max(1, read(total)))} %`),
			figure(t("tokensWritten"), compact.format(total.output)),
		)],
		days: [card(t("agentsByDay"), ...dayChart(agents.days, span))],
		details: [
			card(t("agentsByModel"), dataTable([t("modelName"), ...heads], agents.models.map((row) => [row.model || "?", ...columns(row)]))),
			card(t("agentsByConversation"), dataTable([t("conversation"), ...heads], conversations)),
		],
	};
}

const warned = new Set();
export function onUsage(message) {
	if (!message.heavy || warned.has(message.conversation)) return;
	warned.add(message.conversation);
	if (message.conversation === state.current) notice(t("heavyContext", compact.format(message.context)));
}

// The windows of an account's limits, by the names Claude Code gives them; another one shows its name made readable
const WINDOWS = {
	"five_hour": "fiveHours",
	"seven_day": "week",
	"seven_day_opus": "weekOpus",
	"seven_day_sonnet": "weekSonnet",
};
function windowName(period) {
	if (WINDOWS[period]) return t(WINDOWS[period]);
	const words = period.replaceAll("_", " ");
	return `${words.charAt(0).toUpperCase()}${words.slice(1)}`;
}

function quotaKey(name, plan = state.accounts.labels?.[name]) {
	return plan ? JSON.stringify([plan, name.toLowerCase()]) : name;
}

// An account by its plan, with its own name where another of `names` has the same plan
export function accountLabel(name, names, labels = state.accounts.labels || {}) {
	const plan = Object.hasOwn(labels, name) && labels[name];
	const shared = plan && names.some((other) => other !== name && labels[other] === plan);
	return shared ? `${plan} (${name})` : plan || name;
}

// What an account used of each of its limits, in one line, empty while nothing was told
export function usedOf(name) {
	const used = Object.entries(state.limits[quotaKey(name)]?.used || {});
	return used.map(([period, share]) => `${windowName(period)} ${Math.round(share * 100)} %`).join(" · ");
}

export function rememberLimits(name, limit) {
	const key = quotaKey(name);
	const entry = state.limits[key];
	const resets = { ...entry?.resets };
	for (const period of Object.keys(limit.used)) resets[period] = limit.resets?.[period];
	state.limits[key] = { ...entry, used: { ...entry?.used, ...limit.used }, resets };
	save(LIMITS_KEY, JSON.stringify(state.limits));
}

function quotaMeter(period, used, resetAt) {
	const meter = element("div", "meter");
	const track = element("div", "track");
	const fill = element("div", used >= 0.9 ? "fill high" : "fill");
	fill.style.width = `${100 * (used ?? 0)}%`;
	track.append(fill);
	const label = element("span", "", windowName(period));
	meter.append(label, track);

	if (resetAt) {
		const reset = new Date(resetAt * 1000);
		const clock = element("time");
		clock.dateTime = reset.toISOString();
		meter.title = `${label.textContent} · ${reset.toLocaleString(LOCALE)}`;
		meter.append(clock);
		if (WINDOWS[period]) {
			clock.dataset.period = period;
			label.className = "pace";
		}
	}
	meter.append(element("span", "", used == null ? "?" : `${Math.round(used * 100)} %`));
	return meter;
}

let countdownTimer;
function updateCountdowns() {
	clearTimeout(countdownTimer);
	let next = Infinity;
	for (const clock of document.querySelectorAll("#usage time")) {
		const remaining = Date.parse(clock.getAttribute("datetime")) - Date.now();
		if (remaining <= 0) return renderUsage();
		clock.textContent = t("resetsIn", duration(Math.ceil(remaining / 60000) * 60000));
		next = Math.min(next, remaining % 60000 || 60000);

		const period = clock.getAttribute("data-period");
		if (!period) continue;
		const minutes = period === "five_hour" ? 300 : 7 * 1440;
		const elapsed = Math.max(0, minutes - remaining / 60000);
		const meter = clock.parentElement;
		meter.style.setProperty("--elapsed", String(elapsed / minutes));
		const model = period === "seven_day" ? "" : `${windowName(period)} `;
		meter.querySelector(".pace").textContent = period === "five_hour"
			? `${Math.floor(elapsed / 60)}/${t("fiveHours")}`
			: `${model}${Math.floor(elapsed / 1440) + 1}/${t("shortDays", 7)}`;
	}
	if (Number.isFinite(next)) countdownTimer = setTimeout(updateCountdowns, next);
}
document.addEventListener("visibilitychange", updateCountdowns);

export function renderUsage() {
	const box = $("usage");
	const { names, preferred, by_runner = {} } = state.accounts;
	const labels = { ...state.accounts.labels };
	const grouped = new Map();
	for (const name of names) {
		const key = quotaKey(name);
		if (!grouped.has(key) || name === preferred) grouped.set(key, name);
	}
	const online = grouped.size;
	for (const [key, name] of grouped) {
		const runners = Object.keys(by_runner).filter((runner) => by_runner[runner].some((alias) => quotaKey(alias) === key));
		state.limits[key] = { ...state.limits[key], name, plan: labels[name], runners };
	}
	for (const [key, entry] of Object.entries(state.limits)) {
		for (const [period, reset] of Object.entries(entry.resets || {})) {
			if (reset * 1000 <= Date.now()) {
				entry.used[period] = 0;
				delete entry.resets[period];
			}
		}
		if (!entry.name || grouped.has(key)) continue;
		if (names.includes(entry.name) || entry.runners.every((runner) => Object.hasOwn(by_runner, runner))) {
			delete state.limits[key];
			continue;
		}
		grouped.set(key, entry.name);
		labels[entry.name] = entry.plan;
	}
	save(LIMITS_KEY, JSON.stringify(state.limits));
	const accounts = [...grouped.values()];
	// A click beside an account's name, which picks that account, has the PC read the limits again
	box.onclick = (event) => {
		if ((/** @type {Element} */ (event.target)).closest("button")) return;
		// A tablet's lines of accounts unfold, and fold back
		box.classList.toggle("open");
		send({ kind: "limits" }) || notice(t("noConnection"));
	};
	box.replaceChildren(...accounts.map((name) => {
		const block = element("div", name === preferred ? "account preferred" : "account");
		// With several accounts, a click on one sends the next new conversations there
		const plan = Object.hasOwn(labels, name) && labels[name];
		const label = accountLabel(name, accounts, labels) || t("account");
		const selectable = online > 1 && names.includes(name);
		const title = element(selectable ? "button" : "div", "account-name", label);
		if (selectable) {
			title.title = t(name === preferred ? "preferredAccount" : "preferAccount");
			title.onclick = () => send({ kind: "prefer", account: name }) || notice(t("noConnection"));
		}
		block.append(title);
		const entry = state.limits[quotaKey(name, plan)];
		const windows = { five_hour: null, seven_day: null, ...entry?.used };
		for (const [period, used] of Object.entries(windows)) {
			block.append(quotaMeter(period, used, entry?.resets?.[period]));
		}
		return block;
	}));
	updateCountdowns();
}
