// @ts-check

import { load, save } from "../state.js";
import { $, element } from "../dom.js";
import { ask, confirmAction } from "../dialog.js";
import { t, when } from "../i18n.js";
import { api, reason } from "../hub.js";
import { showPage } from "../conversations.js";
import { works, workersOn } from "../live/works.js";
import { branch, idea, map, received, redo, replay, show, undo } from "./model.js";
import { flush, keep, keepList, kept, keptList, sent, wireOutbox } from "./outbox.js";
import { board, center, drawWorkers, fit, hold, render, reveal, zoom } from "./view.js";
import { visible } from "./lines.js";
import { wireBoard } from "./gestures.js";
import { onKey, status, wireSearch } from "./edit.js";
import { leaveMode, pickWork, select } from "./selection.js";
import { checkPanel, togglePanel, updateTools, wireTools } from "./tools.js";
import { onClipboard } from "./clipboard.js";
import { closeOutline, renderOutline, toggleOutline, wireOutline } from "./outline.js";
import { checkSlides, endPresentation, present, toggleFocus, wirePresent } from "./present.js";
import { hideHistory, wireHistory } from "./history.js";
import { wireExport } from "./export.js";

// The maps page: the list of maps, and the open map, which every change of another device reaches as the hub tells it.
// Without the hub, both show as this device last knew them, and the changes wait in the outbox

const MAP_KEY = "claire.map";
const KEEP_MS = 500;

/** @type {Protocol.ToClient.MapEntry[]} */
let listed = [];
// The map the user asked for last, which one still being read may no longer be
let wanted = "";
let keeping = 0;

export function wireMaps() {
	map.changed = changed;
	map.stale = () => {
		status(t("mapReloaded"));
		openMap(map.id);
	};
	wireOutbox((id, why) => {
		// What this device shows of the map holds the refused change: no revision of the hub is that one
		const held = kept(id);
		if (held) keep(id, { ...held, revision: -1 });
		if (map.id !== id || map.past) return;
		map.revision = -1;
		status(t("mapRefused", why));
		openMap(id);
	});
	wireBoard();
	works.shown.push(drawWorkers, renderList);
	wireTools();
	wireSearch();
	wireOutline();
	wirePresent();
	wireHistory(openMap);
	wireExport();
	document.addEventListener("keydown", onKey);
	for (const kind of ["copy", "cut", "paste"]) document.addEventListener(kind, onClipboard);
	addEventListener("pagehide", keepOpen);
	document.addEventListener("visibilitychange", () => { if (document.hidden) keepOpen(); });
	const views = { outline: () => toggleOutline("ideas"), tasks: () => toggleOutline("tasks"), present, focus: toggleFocus, theme: () => togglePanel("theme") };
	$("map-view-menu").onclick = (event) => {
		const { view } = /** @type {HTMLElement} */ (event.target).dataset;
		if (!view) return;
		$("map-view-menu").hidePopover();
		views[view]();
	};
	$("map-undo").onclick = undo;
	$("map-redo").onclick = redo;
	$("map-fit").onclick = () => fit();
	$("map-zoom-in").onclick = () => zoom(1.2);
	$("map-zoom-out").onclick = () => zoom(1 / 1.2);
	$("map-back").onclick = () => (map.id ? closeMap() : showPage(""));
	$("map-new").onclick = newMap;
	/** @type {HTMLInputElement} */
	const file = $("map-import");
	$("map-import-button").onclick = () => file.click();
	file.onchange = async () => {
		const chosen = file.files[0];
		file.value = "";
		if (!chosen) return;
		try {
			const { id } = await (await api("/api/maps/import", { method: "POST", body: await chosen.arrayBuffer() })).json();
			openMap(id);
		} catch (error) {
			status(t("mapImportFailed", reason(error)));
		}
	};
}

// Shows the map after any change of it, what it no longer has being no longer selected
function changed() {
	for (const id of board.picked) if (!map.ideas.has(id)) board.picked.delete(id);
	if (!board.picked.has(board.selected)) board.selected = [...board.picked].at(-1) || "";
	if (board.link && !idea(board.link.from)?.links?.[board.link.index]) board.link = null;
	if (board.slide) checkSlides();
	render();
	renderOutline();
	updateTools();
	checkPanel();
	if (board.selected) reveal(board.selected);
	$("map-undo").toggleAttribute("disabled", !map.undo.length);
	$("map-redo").toggleAttribute("disabled", !map.redo.length);
	keeping ||= setTimeout(keepOpen, KEEP_MS);
}

function keepOpen() {
	clearTimeout(keeping);
	keeping = 0;
	if (map.root && !map.past) keep(map.id, { revision: map.revision, ideas: branch(map.root).map(idea) });
}

export async function showMaps() {
	showPage("maps");
	const last = load(MAP_KEY);
	if (last && !map.id) openMap(last);
	else if (!map.id) listMaps();
}

/**
 * Shows the idea a session works on in its map, the one that folds it when it is in a folded branch
 * @param {string} mapId
 * @param {string} ideaId
 */
export async function showIdea(mapId, ideaId) {
	showPage("maps");
	if (map.id !== mapId) await openMap(mapId);
	const shown = map.id === mapId && visible(ideaId);
	if (!shown) return;
	select(shown);
	center(shown);
}

/**
 * Has the user press the idea a session works on, in the map it already said or in the one they open
 * @param {string} conversation
 * @param {string} name The name of its session
 */
export function pickIdea(conversation, name, mapId = "") {
	if (mapId && map.id !== mapId) {
		showPage("maps");
		openMap(mapId);
	} else showMaps();
	pickWork(conversation, name);
}

async function listMaps() {
	$("maps-list").hidden = false;
	$("map-area").hidden = true;
	$("map-title").textContent = t("maps");
	try {
		listed = await (await api("/api/maps")).json();
		keepList(listed);
	} catch (error) {
		status(reason(error));
		listed = keptList();
	}
	renderList();
}

function renderList() {
	const live = listed.filter((entry) => !entry.deleted);
	const binned = listed.filter((entry) => entry.deleted);
	const working = (/** @type {string} */ id) => [...workersOn(id).values()].flat().length;
	const detail = (/** @type {Protocol.ToClient.MapEntry} */ entry) => [t("mapIdeas", entry.ideas, when(entry.updated)), working(entry.id) ? t("liveWorking", working(entry.id)) : ""].filter(Boolean).join(", ");
	$("maps-cards").replaceChildren(...live.map((entry) => card(entry, detail(entry), t("mapDelete"), BIN, async () => {
		if (!await confirmAction(t("mapDeleteConfirm", entry.title), "mapDelete")) return;
		await api(`/api/maps/${entry.id}`, { method: "DELETE" }).catch((error) => status(reason(error)));
	})));
	$("maps-bin-cards").replaceChildren(...binned.map((entry) => card(entry, t("mapBinned", when(entry.deleted)), t("mapRestoreMap"), RESTORE, async () => {
		await api(`/api/maps/${entry.id}/restore`, { method: "POST" }).catch((error) => status(reason(error)));
	})));
	$("maps-empty").hidden = Boolean(live.length);
	$("maps-bin").hidden = !binned.length;
}

const BIN = '<path d="M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3"/>';
const RESTORE = '<path d="M4 12a8 8 0 1 0 2.3-5.7L4 8.5M4 4v4.5h4.5"/>';

/**
 * A map of the list, which opens unless it is in the bin
 * @param {Protocol.ToClient.MapEntry} entry
 * @param {string} detail
 * @param {string} label
 * @param {string} icon
 * @param {() => Promise<void>} act
 */
function card(entry, detail, label, icon, act) {
	const shown = element("div", "map-card");
	const open = element("button", "map-open");
	open.type = "button";
	open.disabled = Boolean(entry.deleted);
	open.append(element("strong", "", entry.title || t("mapUntitled")), element("span", "", detail));
	open.onclick = () => openMap(entry.id);
	const action = element("button", "icon small", "");
	action.type = "button";
	action.title = action.ariaLabel = label;
	action.innerHTML = `<svg viewBox="0 0 24 24" aria-hidden="true">${icon}</svg>`;
	action.onclick = act;
	shown.append(open, action);
	return shown;
}

async function newMap() {
	const title = (await ask(t("mapNewTitle"), ""))?.trim();
	if (!title) return;
	try {
		const { id } = await (await api("/api/maps", {
			method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ title }),
		})).json();
		openMap(id);
	} catch (error) {
		status(reason(error));
	}
}

// Shows a map as this device last knew it, then as the hub has it once the hub has the changes made here
async function openMap(id) {
	wanted = id;
	const held = map.id !== id && kept(id);
	if (held) display(id, held);
	let data;
	let known;
	try {
		do {
			await flush();
			known = sent.size;
			data = await (await api(`/api/maps/${id}`)).json();
			// A change made meanwhile may be missing from what was read
		} while (sent.size !== known);
	} catch (error) {
		if (wanted !== id) return;
		status(error.status ? reason(error) : t("mapOffline"));
		if (error.status ? error.status !== 404 : map.id === id) return;
		if (map.id) closeMap();
		else {
			save(MAP_KEY, "");
			listMaps();
		}
		return;
	}
	if (wanted === id && !map.past && (map.id !== id || data.revision !== map.revision)) display(id, data);
}

/** @param {string} id @param {{ revision: number, ideas: import("./model.js").Idea[] }} data */
function display(id, { revision, ideas }) {
	const first = map.id !== id;
	show(id, revision, ideas);
	if (first) {
		Object.assign(map, { undo: [], redo: [] });
		select("");
	}
	replay();
	save(MAP_KEY, id);
	$("maps-list").hidden = true;
	$("map-area").hidden = false;
	map.changed();
	$("map-title").textContent = idea(map.root)?.title.split("\n")[0] || t("mapUntitled");
	if (!first) return;
	fit();
	hold(board.aim);
}

function closeMap() {
	wanted = "";
	hideHistory();
	keepOpen();
	endPresentation();
	closeOutline();
	leaveMode();
	document.body.classList.remove("map-focus");
	save(MAP_KEY, "");
	Object.assign(map, { id: "", root: "", ideas: new Map(), children: new Map(), undo: [], redo: [] });
	select("");
	render();
	listMaps();
}

// What the hub tells of the maps

/** @param {Protocol.ToClient.Maps} message */
export function onMaps(message) {
	listed = message.maps;
	keepList(listed);
	renderList();
	const open = listed.find((entry) => entry.id === map.id && !entry.deleted);
	if (map.id && !open) closeMap();
	else if (open) $("map-title").textContent = open.title.split("\n")[0] || t("mapUntitled");
}

/** @param {Protocol.ToClient.MapChanged} message */
export function onMapChanged(message) {
	received(message);
}

// A page that was away may have missed changes, and made some: the hub gets them, then the open map or the list is read again,
// a past version staying until the user goes back from it
export function onHello() {
	if (map.id && !map.past) openMap(map.id);
	else flush();
	if (!map.id && !wanted && !$("maps").hidden) listMaps();
}

