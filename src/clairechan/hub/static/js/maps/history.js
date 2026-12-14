// @ts-check

import { $, element } from "../dom.js";
import { stamp, t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { changesTo, commit, map, show } from "./model.js";
import { select, status } from "./edit.js";

// The map's history: every change the hub kept, with its time and its device, the map shown as it was after any of them,
// read only, and made so again in one step that Ctrl+Z takes back

// The changes of one device less than this apart show as one moment
const MOMENT_S = 600;

/** @typedef {{ revision: number, at: number, device: string, changes: number }} Version */

/** @type {{ undo: typeof map.undo, redo: typeof map.redo } | null} */
let stashed = null;

/** @param {(id: string) => Promise<void>} reopen */
export function wireHistory(reopen) {
	$("map-history").onclick = () => ($("map-versions").hidden ? listVersions() : leave(reopen));
	$("map-now").onclick = () => leave(reopen);
	$("map-restore").onclick = async () => {
		const ideas = [...map.ideas.values()];
		await leave(reopen);
		const changes = changesTo(ideas);
		commit(changes);
		status(t(changes.length ? "mapRestored" : "mapSame"));
	};
}

async function listVersions() {
	/** @type {Version[]} */
	let versions;
	try {
		versions = await (await api(`/api/maps/${map.id}/history`)).json();
	} catch (error) {
		status(reason(error));
		return;
	}
	/** @type {Version[]} */
	const moments = [];
	for (const version of versions) {
		const last = moments.at(-1);
		if (last?.revision && last.device === version.device && version.at - last.at < MOMENT_S) {
			Object.assign(last, { revision: version.revision, at: version.at, changes: last.changes + version.changes });
		} else moments.push({ ...version });
	}
	$("map-versions-list").replaceChildren(...moments.reverse().map((moment) => {
		const row = element("button", "map-version");
		row.type = "button";
		const what = !moment.revision ? t("mapVersionStart") : t(moment.changes === 1 ? "mapOneChange" : "mapChanges", moment.device, moment.changes);
		row.append(element("time", "", stamp(moment.at).textContent), element("span", "", what));
		row.onclick = () => showVersion(moment, row);
		return row;
	}));
	$("map-versions").hidden = false;
}

/** @param {Version} moment @param {HTMLElement} row */
async function showVersion(moment, row) {
	let data;
	try {
		data = await (await api(`/api/maps/${map.id}?revision=${moment.revision}`)).json();
	} catch (error) {
		status(reason(error));
		return;
	}
	stashed ??= { undo: map.undo, redo: map.redo };
	select("");
	show(map.id, data.revision, data.ideas);
	map.past = true;
	map.changed();
	for (const each of $("map-versions-list").children) each.toggleAttribute("aria-current", each === row);
	$("map-area").classList.add("past");
	$("map-past").hidden = false;
	$("map-past-when").textContent = t("mapPast", stamp(moment.at).textContent);
}

// Hides the history, and gives back the undo steps of the map as it is when the page showed a past version
export function hideHistory() {
	$("map-versions").hidden = $("map-past").hidden = true;
	$("map-area").classList.remove("past");
	const steps = map.past ? stashed : null;
	map.past = false;
	stashed = null;
	return steps;
}

/** @param {(id: string) => Promise<void>} reopen */
async function leave(reopen) {
	const steps = hideHistory();
	if (!steps) return;
	await reopen(map.id);
	Object.assign(map, steps);
	map.changed();
}

