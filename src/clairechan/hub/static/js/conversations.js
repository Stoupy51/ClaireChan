// @ts-check

import { CHILDREN_KEY, CURRENT_KEY, save, state } from "./state.js";
import { $, closeDrawer, element } from "./dom.js";
import { t, when } from "./i18n.js";
import { api, reason, send } from "./hub.js";
import { notice, renderThread, toBottom } from "./thread.js";
import { clearAttachments, renderAttachments } from "./attachments.js";
import { renderUsage } from "./usage.js";
import { contextOpen, placeContext, refreshContext } from "./context.js";
import { machineBadge, machineMover, machineName, machinePicker, modelPickers, renderRunners } from "./machines.js";
import { showSettings } from "./settings.js";
import { listen } from "./voice.js";

// A child session Claire started in the background: read only, told by the PC as it runs, then ends or fails
const CHILD_STATES = { running: "childRunning", done: "childDone", failed: "childFailed" };
export const isChild = (id) => Boolean(state.conversations.get(id)?.child);

// A turn runs: one sent through the hub, or a child session still at work
export function isBusy(id) {
	return state.busy.has(id) || state.conversations.get(id)?.child === "running";
}

function childState(conversation) {
	return element("span", `child-state ${conversation.child}`, t(CHILD_STATES[conversation.child] || "childDone"));
}

// A branch leaving the main line, the mark of a child session in the list and the bar
function childIcon() {
	const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	icon.setAttribute("viewBox", "0 0 24 24");
	icon.setAttribute("aria-hidden", "true");
	icon.classList.add("child-icon");
	const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
	path.setAttribute("d", "M6 3v12M6 15a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM18 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM18 9c0 5-12 4-12 6");
	icon.append(path);
	return icon;
}

// The conversation the PC's voice talks to, which its push to talk goes to
function voiceBadge() {
	const badge = element("span", "voice", t("assistant"));
	badge.title = t("voiceBadge");
	return badge;
}

export function title(conversation) {
	return conversation?.title || t("newConversation");
}

// Conversations

// The settings or the consumption take the place of the conversation, until one is opened or the back button pressed
export function showPage(page) {
	state.page = page;
	for (const id of ["settings", "consumption"]) $(id).hidden = id !== page;
	document.querySelector("main").hidden = Boolean(page);
	for (const button of $("views").querySelectorAll("button")) {
		if (button.dataset.view === page) button.setAttribute("aria-current", "page");
		else button.removeAttribute("aria-current");
	}
	placeContext();
	closeDrawer();
}

export async function open(id) {
	showSettings(false);
	state.current = id;
	state.pending = null;
	save(CURRENT_KEY, id);
	listen();
	state.unread.delete(id);
	state.stick = true;
	closeDrawer();
	renderAll();
	if (contextOpen()) refreshContext();
	if (id && !state.loaded.has(id) && !state.loading.has(id)) await loadHistory(id);
}

// A conversation's history, and the events that came while it was fetched, which a new hello or its deletion drops
export async function loadHistory(id) {
	const arrived = [];
	state.loading.set(id, arrived);
	state.unreachable.delete(id);
	try {
		const events = await (await api(`/api/conversations/${encodeURIComponent(id)}/events`)).json();
		if (state.loading.get(id) !== arrived) return;
		const known = new Set(events.map((event) => event.id));
		state.events.set(id, [...events, ...arrived.filter((event) => !event.id || !known.has(event.id))]);
		state.loaded.add(id);
	} catch (error) {
		if (state.loading.get(id) !== arrived) return;
		state.unreachable.set(id, reason(error));
	}
	state.loading.delete(id);
	if (id === state.current) renderThread();
}

export function prompt(text) {
	text = text.trim();
	const images = state.attachments.map(({ type, data }) => ({ type, data }));
	if (!text && !images.length) return false;
	const first = state.current ? {} : { runner: state.picked || "", ...state.draft };
	if (!send({ kind: "prompt", conversation: state.current, text, images, ...first })) {
		notice(t("noConnection"));
		return false;
	}
	if (!state.current) state.pending = text;
	if (images.length) clearAttachments();
	toBottom();
	return true;
}

export function rename() {
	const conversation = state.conversations.get(state.current);
	const name = conversation && window.prompt(t("renamePrompt"), conversation.title || "");
	if (name?.trim()) send({ kind: "rename", conversation: conversation.id, title: name.trim() });
}

export function remove() {
	const conversation = state.conversations.get(state.current);
	if (conversation && window.confirm(t("deleteConfirm", title(conversation)))) send({ kind: "delete", conversation: conversation.id });
}

// Rendering

export function renderAll() {
	renderRunners();
	renderList();
	renderBar();
	renderThread();
	renderUsage();
}

// The folder and git branch the conversation works in, as its runner told them at the end of its last turn

function renderPlace(conversation) {
	const place = conversation && (state.places[conversation.id] || { cwd: conversation.cwd, branch: "" });
	$("place").hidden = !place || !(place.cwd || place.branch);
	if ($("place").hidden) return;
	$("place").replaceChildren();
	if (place.cwd) {
		// A narrow screen wraps the folder after one of its separators rather than inside a name
		const folder = element("span", "folder");
		folder.append(...place.cwd.split(/(?<=[\\/])/).flatMap((part) => [part, document.createElement("wbr")]));
		$("place").append(folder);
	}
	if (place.branch) $("place").append(element("span", "branch", place.branch));
}

function conversationItem(conversation) {
	const child = conversation.child ? ` child ${conversation.child}` : "";
	const item = element("button", `item${child}${conversation.id === state.current ? " current" : ""}`);
	item.type = "button";
	item.append(element("span", "label", title(conversation)));
	const meta = element("span", "meta");
	meta.append(element("span", "", when(conversation.updated)));
	if (conversation.child) {
		const status = t(CHILD_STATES[conversation.child] || "childDone");
		const dot = element("span", `child-state ${conversation.child}`);
		dot.setAttribute("aria-label", status);
		meta.append(dot);
		item.title = `${status} · ${machineName(conversation.runner || "pc")}`;
	} else {
		if (conversation.runner) meta.append(machineBadge(conversation.runner));
		if (conversation.id === state.voice) meta.append(voiceBadge());
		if (state.busy.has(conversation.id)) meta.append(element("span", "busy", t("working")));
	}
	if (state.unread.has(conversation.id)) meta.append(element("span", "unread", t("fresh")));
	item.append(meta);
	item.onclick = () => open(conversation.id);
	return item;
}

// The child sessions that stay unfolded: those running or open, those ended (even unread) only once the section is unfolded
function childShown(child, open, current) {
	return open || child.child === "running" || child.id === current;
}

// The child sessions sit under the conversations, at the foot of the drawer: those running or open always, those ended once unfolded
function childSection(children) {
	const running = children.filter((child) => child.child === "running").length;
	const shown = (child) => childShown(child, state.childrenOpen, state.current);
	const folded = children.filter((child) => !shown(child));
	const hidden = folded.length;
	const head = element("button", `section-head${state.childrenOpen ? " open" : ""}`);
	head.type = "button";
	head.title = t("childSessionTitle");
	head.setAttribute("aria-expanded", String(state.childrenOpen));
	head.append(childIcon(), element("span", "section-name", t("childSessions")));
	if (running) head.append(element("span", "busy", t("childCount", running)));
	if (hidden) head.append(element("span", "count", t("childHidden", hidden)));
	if (folded.some((child) => state.unread.has(child.id))) head.append(element("span", "unread", t("fresh")));
	head.onclick = () => {
		state.childrenOpen = !state.childrenOpen;
		save(CHILDREN_KEY, state.childrenOpen ? "1" : "");
		renderList();
	};
	return [head, ...children.filter(shown).map(conversationItem)];
}

export function renderList() {
	const sorted = [...state.conversations.values()].sort((a, b) => b.updated - a.updated);
	const children = sorted.filter((conversation) => conversation.child);
	const items = sorted.filter((conversation) => !conversation.child).map(conversationItem);
	$("list").replaceChildren(...items);
	$("children").replaceChildren(...(children.length ? childSection(children) : []));
}

export function renderBar() {
	const conversation = state.conversations.get(state.current);
	$("title").textContent = title(conversation);
	$("rename").hidden = $("delete").hidden = $("more").hidden = $("toggle-context").hidden = !conversation;
	placeContext();
	const child = Boolean(conversation?.child);
	const pc = Boolean(conversation) && !child && state.runners.includes("pc");
	$("listen").hidden = !pc || conversation.id === state.voice;
	$("unlisten").hidden = !pc || conversation.id !== state.voice;
	/** @type {HTMLTextAreaElement} */ ($("text")).placeholder = t(child ? "writeToChild" : "writeTo");
	const runner = conversation?.runner;
	const away = Boolean(runner) && !child && !state.runners.includes(runner);
	$("away").hidden = !away;
	$("away").textContent = away ? t("awayNote", machineName(runner)) : "";
	$("where").replaceChildren();
	renderAttachments();
	if (child) {
		const tag = element("span", "info child-tag", t("childSession"));
		tag.title = t("childSessionTitle");
		tag.prepend(childIcon());
		$("where").append(tag, childState(conversation), machineBadge(runner || "pc"));
		renderPlace(conversation);
		$("stop").hidden = true;
		return;
	}
	if (!conversation) $("where").append(machinePicker());
	else $("where").append(machineMover(conversation));
	if (runner && conversation.account) $("where").append(element("span", "info account", conversation.account));
	$("where").append(...modelPickers(conversation || state.draft));
	if (conversation && conversation.id === state.voice) $("where").append(voiceBadge());
	if (conversation && state.busy.has(conversation.id)) $("where").append(element("span", "busy", t("working")));
	renderPlace(conversation);
	$("stop").hidden = !conversation || !state.busy.has(conversation.id);
}
