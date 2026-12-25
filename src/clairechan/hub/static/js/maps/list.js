// @ts-check

import { $, element } from "../dom.js";
import { confirmAction } from "../dialog.js";
import { ago, moment, t, when } from "../i18n.js";
import { api, reason } from "../hub.js";
import { works, workersOn } from "../live/works.js";
import { keepList, keptList, sketched } from "./outbox.js";
import { dueLabel, dueState } from "./view.js";
import { drawSketch } from "./sketch.js";
import { status } from "./edit.js";

// The list of maps: a card per map with its drawing and what it holds, the maps of the bin under them.
// A drawing is read once its card shows on the screen, and again when the hub tells the map changed

const BIN = '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>';
const RESTORE = '<path d="M4 12a8 8 0 1 0 2.3-5.7L4 8.5M4 4v4.5h4.5"/>';
const MINUTE_MS = 60_000;

/**
 * A card kept from a render to the next. `read` is what its drawing shows, null until read, and `drawn` the size it was drawn at
 * @typedef {{
 *   entry: Protocol.ToClient.MapEntry, node: HTMLElement, sketch: HTMLElement, facts: HTMLElement,
 *   read: Awaited<ReturnType<typeof sketched>>, reading: boolean, onScreen: boolean, drawn: string,
 * }} Card
 */

/** @type {Protocol.ToClient.MapEntry[]} */
let listed = [];
/** @type {Map<string, Card>} */
const cards = new Map();
/** @type {(id: string) => void} */
let open = () => {};

const onScreen = new IntersectionObserver((entries) => {
	for (const { target, isIntersecting } of entries) {
		const card = cards.get(/** @type {HTMLElement} */ (target).dataset.map);
		if (!card) continue;
		card.onScreen = isIntersecting;
		refresh(card);
	}
});
const resized = new ResizeObserver((entries) => {
	for (const { target } of entries) {
		const card = cards.get(/** @type {HTMLElement} */ (target).dataset.map);
		if (card) refresh(card);
	}
});

/** @param {(id: string) => void} opens Opens a map of the list */
export function wireList(opens) {
	open = opens;
	works.shown.push(renderList);
	setInterval(() => { if (!document.hidden) for (const card of cards.values()) tell(card); }, MINUTE_MS);
}

export async function listMaps() {
	$("maps-list").hidden = false;
	$("map-area").hidden = true;
	$("map-title").textContent = t("maps");
	// The maps as this device last knew them, until the hub answers or in its place
	listed = keptList();
	if (listed.length) renderList();
	try {
		setMaps(await (await api("/api/maps")).json());
	} catch (error) {
		status(reason(error));
	}
}

/** @param {Protocol.ToClient.MapEntry[]} maps */
export function setMaps(maps) {
	listed = maps;
	keepList(maps);
	renderList();
}

// Has a map drawn again though its revision is the same, as this device may have changed it without the hub
/** @param {string} id */
export function redraw(id) {
	const card = cards.get(id);
	if (card) card.read = null;
}

function renderList() {
	const live = listed.filter((entry) => !entry.deleted);
	const binned = listed.filter((entry) => entry.deleted);
	const ids = new Set(live.map(({ id }) => id));
	for (const [id, { sketch }] of cards) {
		if (ids.has(id)) continue;
		onScreen.unobserve(sketch);
		resized.unobserve(sketch);
		cards.delete(id);
	}
	$("maps-cards").replaceChildren(...live.map((entry) => cardOf(entry).node));
	$("maps-bin-cards").replaceChildren(...binned.map(binnedCard));
	$("maps-empty").hidden = Boolean(live.length);
	$("maps-bin").hidden = !binned.length;
}

/** @param {Protocol.ToClient.MapEntry} entry */
function cardOf(entry) {
	const card = cards.get(entry.id) || newCard(entry);
	card.entry = entry;
	card.node.querySelector("strong").textContent = entry.title.split("\n")[0] || t("mapUntitled");
	tell(card);
	refresh(card);
	return card;
}

/** @param {Protocol.ToClient.MapEntry} entry @returns {Card} */
function newCard(entry) {
	const { id } = entry;
	const node = element("div", "map-card");
	const opening = element("button", "map-open");
	opening.type = "button";
	opening.onclick = () => open(id);
	const sketch = element("div", "map-sketch");
	sketch.dataset.map = id;
	const facts = element("div", "map-facts");
	opening.append(sketch, element("strong"), facts);
	node.append(opening, action(t("mapDelete"), BIN, async () => {
		if (!await confirmAction(t("mapDeleteConfirm", card.entry.title), "mapDelete")) return;
		await api(`/api/maps/${id}`, { method: "DELETE" }).catch((error) => status(reason(error)));
	}));
	/** @type {Card} */
	const card = { entry, node, sketch, facts, read: null, reading: false, onScreen: false, drawn: "" };
	cards.set(id, card);
	onScreen.observe(sketch);
	resized.observe(sketch);
	return card;
}

/** @param {Protocol.ToClient.MapEntry} entry */
function binnedCard({ id, title, deleted }) {
	const node = element("div", "map-binned");
	const words = element("div");
	words.append(element("strong", "", title.split("\n")[0] || t("mapUntitled")), element("span", "", t("mapBinned", when(deleted))));
	node.append(words, action(t("mapRestoreMap"), RESTORE, async () => {
		await api(`/api/maps/${id}/restore`, { method: "POST" }).catch((error) => status(reason(error)));
	}));
	return node;
}

/** @param {string} label @param {string} icon @param {() => Promise<void>} act */
function action(label, icon, act) {
	const button = element("button", "icon small");
	button.type = "button";
	button.title = button.ariaLabel = label;
	button.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${icon}</svg>`;
	button.onclick = act;
	return button;
}

// What a map holds and when it last changed, then how far its tasks are, the next one due and the sessions at work on it
/** @param {Card} card */
function tell({ entry, facts, read }) {
	const changed = element("span", "", t(entry.ideas === 1 ? "mapOneIdea" : "mapIdeas", entry.ideas, ago(entry.updated)));
	changed.title = moment(entry.updated);
	const more = element("span", "map-tasks");
	const tasks = read ? read.ideas.filter(({ task }) => task) : [];
	const toDo = tasks.filter(({ task }) => task === "todo");
	const working = [...workersOn(entry.id).values()].flat().length;
	if (working) more.append(element("span", "map-working", t("liveWorking", working)));
	if (tasks.length) more.append(element("span", "", t("mapTasksDone", tasks.length - toDo.length, tasks.length)));
	const [next] = toDo.map(({ due }) => due).filter(Boolean).sort();
	if (next) {
		const due = element("span", "idea-mark", t("mapNextDue", dueLabel(next)));
		due.dataset.due = dueState(next);
		more.append(due);
	}
	facts.replaceChildren(changed, more);
}

// Reads the drawing of a card on the screen when it lacks the last change, and draws it when it or its size changed
/** @param {Card} card */
async function refresh(card) {
	if (!card.onScreen || card.reading) return;
	if (!card.read || card.read.revision < card.entry.revision) {
		const { entry } = card;
		card.reading = true;
		card.read = await sketched(entry);
		card.reading = false;
		card.drawn = "";
		tell(card);
		if (card.entry.revision > entry.revision) return refresh(card);
	}
	const { sketch, read } = card;
	const size = `${sketch.clientWidth} ${sketch.clientHeight}`;
	if (!read) sketch.replaceChildren(element("span", "map-empty", t("mapNoSketch")));
	else if (sketch.clientWidth && card.drawn !== size) {
		drawSketch(sketch, read.ideas);
		card.drawn = size;
	}
}

