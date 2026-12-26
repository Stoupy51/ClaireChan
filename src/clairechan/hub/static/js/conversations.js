// @ts-check

import { CHILDREN_KEY, CURRENT_KEY, save, state } from "./state.js";
import { dayRows } from "./days.js";
import { $, closeDrawer, element } from "./dom.js";
import { ask, confirmAction } from "./dialog.js";
import { t, when } from "./i18n.js";
import { api, reason, send } from "./hub.js";
import { notice, renderThread, toBottom } from "./thread.js";
import { clearAttachments, renderAttachments } from "./attachments.js";
import { renderUsage } from "./usage.js";
import { accountPicker } from "./accounts.js";
import { contextOpen, placeContext, refreshContext, renderGauge } from "./context.js";
import { chosen, machineBadge, machineMover, machineName, machinePicker, modelPickers, renderRunners } from "./machines.js";
import { showSettings } from "./settings.js";
import { listen } from "./voice.js";
import { renderCall } from "./call.js";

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
	for (const id of ["settings", "consumption", "maps", "live"]) $(id).hidden = id !== page;
	document.querySelector("main").hidden = Boolean(page);
	for (const button of $("views").querySelectorAll("button")) {
		if (button.dataset.view === page) button.setAttribute("aria-current", "page");
		else button.removeAttribute("aria-current");
	}
	if (page) $(page).append($("call-bar"));
	else $("composer").before($("call-bar"));
	renderCall();
	placeContext();
	closeDrawer();
}

export async function open(id, through = 0) {
	showSettings(false);
	state.current = id;
	state.pending = null;
	save(CURRENT_KEY, id);
	listen();
	state.unread.delete(id);
	state.stick = true;
	closeDrawer();
	renderAll();
	if (contextOpen() || isChild(id)) refreshContext();
	// The gauge of the header shows what the panel would, asked once: measuring costs the conversation's machine a process
	else if (id && !state.contexts[id]) send({ kind: "context", conversation: id });
	if (through && !state.events.get(id)?.some((event) => event.id === through)) await loadHistory(id, through);
	else if (id && !state.loaded.has(id) && !state.loading.has(id)) await loadHistory(id);
	if (through && state.current === id) {
		const match = $("thread").querySelector(`[data-event="${through}"]`);
		if (!match) return;
		match.classList.add("match");
		if (match instanceof HTMLDetailsElement) match.open = true;
		/** @type {HTMLButtonElement | null} */
		const unfold = match.querySelector(".unfold");
		if (match.classList.contains("folded")) unfold?.click();
		state.stick = false;
		match.scrollIntoView({ block: "center" });
	}
}

// A conversation's history, and the events that came while it was fetched, which a new hello or its deletion drops
export async function loadHistory(id, through = 0) {
	const arrived = [];
	state.loaded.delete(id);
	state.loading.set(id, arrived);
	state.unreachable.delete(id);
	try {
		const response = await api(`/api/conversations/${encodeURIComponent(id)}/events?recent=1&through=${through}`);
		const events = await response.json();
		if (state.loading.get(id) !== arrived) return;
		if (response.headers.get("X-Earlier") === "1") state.earlier.add(id);
		else state.earlier.delete(id);
		const known = new Set(events.map((event) => event.id));
		const history = [...events, ...arrived.filter((event) => !event.id || !known.has(event.id))];
		if (state.childDrafts.has(id)) {
			const previous = new Set(state.events.get(id)?.map((event) => event.id));
			for (const event of history) if (!previous.has(event.id)) confirmChildPrompt(id, event);
		}
		state.events.set(id, history);
		state.loaded.add(id);
	} catch (error) {
		if (state.loading.get(id) !== arrived) return;
		state.unreachable.set(id, reason(error));
	}
	state.loading.delete(id);
	if (id === state.current) renderThread();
}

export async function earlier() {
	const id = state.current;
	const history = state.events.get(id);
	const thread = $("thread");
	try {
		const response = await api(`/api/conversations/${encodeURIComponent(id)}/events?recent=1&before=${history[0].id}`);
		const previous = await response.json();
		if (history !== state.events.get(id)) return;
		if (response.headers.get("X-Earlier") !== "1") state.earlier.delete(id);
		state.events.set(id, previous.concat(history));
		if (id !== state.current) return;
		const offset = thread.scrollHeight - thread.scrollTop;
		state.stick = false;
		renderThread();
		thread.scrollTop = thread.scrollHeight - offset;
	} catch (error) {
		if (id === state.current) notice(reason(error));
	}
}

let pendingSearch;
let searching;
const normalized = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();

export function search() {
	clearTimeout(pendingSearch);
	searching?.abort();
	const query = /** @type {HTMLInputElement} */ ($("search")).value.trim();
	const results = $("matches");
	results.hidden = !query;
	$("list").hidden = $("children").hidden = Boolean(query);
	results.replaceChildren();
	if (!query) return;

	const words = normalized(query).split(/\s+/);
	for (const conversation of state.conversations.values()) {
		const label = normalized(title(conversation));
		if (words.every((word) => label.includes(word))) results.append(conversationItem(conversation));
	}
	const controller = new AbortController();
	searching = controller;
	pendingSearch = setTimeout(async () => {
		try {
			const response = await api(`/api/search?q=${encodeURIComponent(query)}`, { signal: controller.signal });
			const matches = await response.json();
			if (controller.signal.aborted) return;
			for (const { conversation, id, excerpt } of matches) {
				const item = state.conversations.get(conversation);
				if (!item) continue;
				const button = conversationItem(item);
				button.append(element("span", "excerpt", excerpt));
				button.onclick = () => open(conversation, id);
				results.append(button);
			}
			if (!results.childElementCount) results.textContent = t("noMatches");
		} catch (error) {
			if (!controller.signal.aborted) results.append(element("div", "alert", reason(error)));
		}
	}, 180);
}

export function confirmChildPrompt(id, event) {
	const drafts = state.childDrafts.get(id);
	if (!drafts || event.kind !== "prompt") return;
	const index = drafts.findIndex(({ text, images }) => images.length
		? event.text?.startsWith((text + " (pictures: ").trimStart())
		: text === event.text);
	if (index >= 0) drafts.splice(index, 1);
	if (!drafts.length) state.childDrafts.delete(id);
}

// The turn a message opened is told by its own steps from the first one on, and is over once the sister session ends
export function settleDrafts(id) {
	for (const draft of state.childDrafts.get(id) || []) draft.opens = false;
}

/** Sends `text` to the open conversation, with `pictures`, or else the ones waiting in the composer. */
export function prompt(text, pictures) {
	text = text.trim();
	const images = pictures || state.attachments.map(({ type, data }) => ({ type, data }));
	if (!text && !images.length) return false;
	const first = state.current ? {} : { runner: state.picked || "", ...state.draft };
	if (!send({ kind: "prompt", conversation: state.current, text, images, ...first })) {
		notice(t("noConnection"));
		return false;
	}
	if (!state.current) state.pending = text;
	if (isChild(state.current)) {
		const drafts = state.childDrafts.get(state.current) || [];
		const previews = images.map(({ type, data }) => `data:${type};base64,${data}`);
		drafts.push({ text, images: previews, at: Date.now() / 1000, opens: !isBusy(state.current) });
		state.childDrafts.set(state.current, drafts);
		renderThread(true);
	}
	if (images.length && !pictures) clearAttachments();
	toBottom();
	return true;
}

export async function rename(conversation) {
	const name = conversation && await ask(t("renamePrompt"), conversation.title || "");
	if (name?.trim()) send({ kind: "rename", conversation: conversation.id, title: name.trim() });
}

export async function remove(conversation) {
	if (conversation && await confirmAction(t("deleteConfirm", title(conversation)), "delete")) send({ kind: "delete", conversation: conversation.id });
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
		if (conversation.runner) item.title = machineName(conversation.runner);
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
		renderChildren();
	};
	return [head, ...children.filter(shown).map(conversationItem)];
}

const newest = (a, b) => b.updated - a.updated;

export function renderChildren() {
	const children = [...state.conversations.values()].filter((item) => item.child).sort(newest);
	$("children").replaceChildren(...(children.length ? childSection(children) : []));
}

export function renderList() {
	const items = [...state.conversations.values()].filter((item) => !item.child).sort(newest);
	// A row under the finger is not replaced: the list is drawn again once it is lifted
	if (!$("list").querySelector(".swipe-row.dragging")) $("list").replaceChildren(...dayRows(items, conversationItem));
	renderChildren();
}

export function renderBar() {
	const conversation = state.conversations.get(state.current);
	$("title").textContent = title(conversation);
	for (const id of ["call", "tasks", "session-messages", "rename", "delete", "more", "toggle-context"]) $(id).hidden = !conversation;
	renderCall();
	placeContext();
	renderGauge();
	const child = Boolean(conversation?.child);
	// Either way round: a sister session becomes a conversation, and a conversation of a Claude account a sister session
	const swap = $("promote");
	swap.hidden = !conversation || isBusy(conversation.id) || (!child && (!conversation.account || chosen(conversation).chatgpt));
	swap.title = swap.ariaLabel = swap.querySelector("span").textContent = t(child ? "promote" : "makeSister");
	const pc = Boolean(conversation) && !child && state.runners.includes("pc");
	const assistant = /** @type {HTMLButtonElement} */ ($("listen"));
	const attached = pc && conversation.id === state.voice;
	assistant.hidden = !pc;
	assistant.disabled = pc && !attached && conversation.runner !== "pc" && isBusy(conversation.id);
	assistant.setAttribute("aria-pressed", String(attached));
	assistant.title = t(attached ? "unlisten" : "listen");
	/** @type {HTMLTextAreaElement} */ ($("text")).placeholder = t(child ? "writeToChild" : "writeTo");
	const runner = conversation?.runner;
	const away = Boolean(runner) && !state.runners.includes(runner);
	$("away").hidden = !away;
	$("away").textContent = away ? t("awayNote", machineName(runner)) : "";
	// News of the hub must not take the model menu from under the finger: the bar is drawn again once it closes
	if ($("where").querySelector(".model-menu:popover-open")?.getAttribute("data-conversation") === state.current) return;
	$("where").replaceChildren();
	renderAttachments();
	if (child) {
		const tag = element("span", "info child-tag", t("childSession"));
		tag.title = t("childSessionTitle");
		tag.prepend(childIcon());
		$("where").append(tag, childState(conversation));
	}
	if (!conversation) $("where").append(machinePicker());
	else $("where").append(machineMover(conversation));
	// A sister session started before its machine told its account still takes another one
	if (runner && (conversation.account || child)) $("where").append(...accountPicker(conversation));
	$("where").append(...modelPickers(conversation || state.draft));
	if (conversation && state.busy.has(conversation.id)) $("where").append(element("span", "busy", t("working")));
	renderPlace(conversation);
	$("stop").hidden = !conversation || !isBusy(conversation.id);
}
