// @ts-check

import { LANG_KEY, ZONE_KEY, load, save, state } from "./state.js";
import { $, element } from "./dom.js";
import { confirmationSettings } from "./dialog.js";
import { resetClocks, stamp, t } from "./i18n.js";
import { api, send } from "./hub.js";
import { notice, renderThread } from "./thread.js";
import { renderList, showPage } from "./conversations.js";

// Every text is written once at start, so a new language reloads the page
export function languagePicker() {
	const own = element("option", "", t("deviceLanguage"));
	own.value = "";
	const languages = [["fr", "Fran\u00e7ais"], ["en", "English"]].map(([code, name]) => {
		const option = element("option", "", name);
		option.value = code;
		return option;
	});
	/** @type {HTMLSelectElement} */
	const picker = $("language");
	picker.replaceChildren(own, ...languages);
	picker.value = load(LANG_KEY);
	picker.onchange = () => {
		save(LANG_KEY, picker.value);
		location.reload();
	};
}

export function zonePicker() {
	const device = Intl.DateTimeFormat().resolvedOptions().timeZone;
	const zones = Intl.supportedValuesOf ? Intl.supportedValuesOf("timeZone") : [];
	const own = element("option", "", t("deviceZone", device));
	own.value = "";
	/** @type {HTMLSelectElement} */
	const picker = $("zone");
	picker.replaceChildren(own, ...zones.map((zone) => {
		const option = element("option", "", zone);
		option.value = zone;
		return option;
	}));
	picker.value = load(ZONE_KEY) || "";
	picker.onchange = () => {
		save(ZONE_KEY, picker.value);
		resetClocks();
		renderList();
		renderThread();
	};
}

export function showSettings(shown) {
	if (shown) $("confirmations").replaceChildren(element("h3", "", t("confirmations")), ...confirmationSettings());
	showPage(shown ? "settings" : "");
}

// Her tools: the PC's matrix, a switch per themed group, per group of actions or MCP server in it, and per tool.
// The PC owns it: a switch goes to the PC, which sends the whole matrix back; while the PC is away, it is read only.
const switchedOff = (path) => state.matrix.off.includes(path);

function above(path) {
	const parts = path.split("/");
	return parts.slice(0, -1).some((_, index) => switchedOff(parts.slice(0, index + 1).join("/")));
}

function toolSwitch(label, path, live) {
	const row = element("label", `toggle tool depth-${path.split("/").length}`);
	if (above(path)) row.classList.add("held");
	const box = document.createElement("input");
	box.type = "checkbox";
	box.checked = !switchedOff(path);
	box.disabled = !live;
	box.onchange = () => send({ kind: "matrix_set", path, on: box.checked, revision: state.matrix.revision });
	row.append(box, element("span", "", label));
	return row;
}

export function renderTools() {
	const body = $("tools");
	const opened = /** @type {NodeListOf<HTMLDetailsElement>} */ (body.querySelectorAll("details[open]"));
	const open = new Set([...opened].map((details) => details.dataset.theme));
	body.replaceChildren();
	if (!state.matrix) {
		body.append(element("p", "muted", t("toolsUnknown")));
		return;
	}
	const live = state.runners.includes("pc");
	if (!live) body.append(element("p", "muted", t("toolsOffline", stamp(state.matrix.at).textContent)));
	for (const theme of state.matrix.themes) {
		const details = element("details", "tool-theme");
		details.dataset.theme = theme.id;
		details.open = open.has(theme.id);
		const summary = element("summary");
		summary.append(toolSwitch(theme.title, theme.id, live));
		details.append(summary);
		for (const item of theme.items) {
			const path = `${theme.id}/${item.id}`;
			details.append(toolSwitch(item.title, path, live));
			for (const tool of item.tools) details.append(toolSwitch(tool, `${path}/${tool}`, live));
		}
		body.append(details);
	}
}

// Notifications: the browser subscribes with the hub's key, and the hub notifies it of each reply and permission request
export async function showSubscription() {
	/** @type {HTMLInputElement} */
	const notify = $("notify");
	if (!("PushManager" in window) || !("serviceWorker" in navigator)) {
		notify.disabled = true;
		notify.parentElement.title = t("noNotifications");
		return;
	}
	const registration = await navigator.serviceWorker.ready;
	notify.checked = Boolean(await registration.pushManager.getSubscription()) && Notification.permission === "granted";
}

export async function subscribe() {
	try {
		if ((await Notification.requestPermission()) !== "granted") throw new Error("refused");
		const key = await (await api("/api/push/key")).json();
		const registration = await navigator.serviceWorker.ready;
		const subscription = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: key.key });
		await api("/api/push", {
			method: "POST",
			headers: { "Content-Type": "application/json" },
			body: JSON.stringify(subscription),
		});
	} catch {
		/** @type {HTMLInputElement} */ ($("notify")).checked = false;
		notice(t("notificationsFailed"));
	}
}

export async function unsubscribe() {
	const registration = await navigator.serviceWorker.ready;
	const subscription = await registration.pushManager.getSubscription();
	if (!subscription) return;
	await api("/api/push", {
		method: "DELETE",
		headers: { "Content-Type": "application/json" },
		body: JSON.stringify({ endpoint: subscription.endpoint }),
	}).catch(() => {});
	await subscription.unsubscribe();
}
