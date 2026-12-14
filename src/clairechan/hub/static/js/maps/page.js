// @ts-check

import { load, save } from "../state.js";
import { $, element } from "../dom.js";
import { t, when } from "../i18n.js";
import { api, reason } from "../hub.js";
import { showPage } from "../conversations.js";
import { map, received, redo, show, undo } from "./model.js";
import { board, center, fit, hold, render, wireBoard, zoom } from "./view.js";
import { onClipboard, onKey, select, status, wireSearch, wireTools } from "./edit.js";
import { hideHistory, wireHistory } from "./history.js";

// The maps page: the list of maps, and the open map, which every change of another device reaches as the hub tells it

const MAP_KEY = "claire.map";

/** @type {Protocol.ToClient.MapEntry[]} */
let listed = [];

export function wireMaps() {
	map.changed = () => {
		render();
		$("map-undo").toggleAttribute("disabled", !map.undo.length);
		$("map-redo").toggleAttribute("disabled", !map.redo.length);
		if (map.ideas.has(board.selected)) select(board.selected);
		else select("");
	};
	map.stale = () => {
		status(t("mapReloaded"));
		openMap(map.id);
	};
	wireBoard();
	wireTools();
	wireSearch();
	wireHistory(openMap);
	document.addEventListener("keydown", onKey);
	for (const kind of ["copy", "cut", "paste"]) document.addEventListener(kind, onClipboard);
	$("map-undo").onclick = undo;
	$("map-redo").onclick = redo;
	$("map-fit").onclick = fit;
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

export async function showMaps() {
	showPage("maps");
	const last = load(MAP_KEY);
	if (last && !map.id) openMap(last);
	else if (!map.id) listMaps();
}

async function listMaps() {
	$("maps-list").hidden = false;
	$("map-area").hidden = true;
	$("map-title").textContent = t("maps");
	try {
		listed = await (await api("/api/maps")).json();
	} catch (error) {
		status(reason(error));
	}
	renderList();
}

function renderList() {
	const live = listed.filter((entry) => !entry.deleted);
	const binned = listed.filter((entry) => entry.deleted);
	$("maps-cards").replaceChildren(...live.map((entry) => card(entry, t("mapIdeas", entry.ideas, when(entry.updated)), t("mapDelete"), BIN, async () => {
		if (!window.confirm(t("mapDeleteConfirm", entry.title))) return;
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
	const title = window.prompt(t("mapNewTitle"))?.trim();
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

async function openMap(id) {
	let data;
	try {
		data = await (await api(`/api/maps/${id}`)).json();
	} catch (error) {
		save(MAP_KEY, "");
		map.id = "";
		status(reason(error));
		listMaps();
		return;
	}
	const first = map.id !== id;
	save(MAP_KEY, id);
	$("maps-list").hidden = true;
	$("map-area").hidden = false;
	show(id, data.revision, data.ideas);
	board.selected = "";
	render();
	map.changed();
	$("map-title").textContent = data.ideas[0]?.title.split("\n")[0] || t("mapUntitled");
	if (!first) return;
	// A whole map is unreadable at a phone's width: it opens on its root instead
	if (matchMedia("(max-width: 760px)").matches) {
		board.aim.scale = 1;
		center(map.root);
	} else fit();
	hold(board.aim);
}

function closeMap() {
	hideHistory();
	save(MAP_KEY, "");
	Object.assign(map, { id: "", root: "", ideas: new Map(), children: new Map() });
	select("");
	render();
	listMaps();
}

// What the hub tells of the maps

/** @param {Protocol.ToClient.Maps} message */
export function onMaps(message) {
	listed = message.maps;
	renderList();
	const open = listed.find((entry) => entry.id === map.id && !entry.deleted);
	if (map.id && !open) closeMap();
	else if (open) $("map-title").textContent = open.title.split("\n")[0] || t("mapUntitled");
}

/** @param {Protocol.ToClient.MapChanged} message */
export function onMapChanged(message) {
	received(message);
}

// A page that was away may have missed changes: the open map is read again once nothing waits to be sent,
// or when the user goes back to it from its history
export function onHello() {
	if (map.id && !map.unsent.length && !map.past) openMap(map.id);
}

