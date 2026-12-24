// @ts-check

import { send } from "../hub.js";
import { isBusy } from "../conversations.js";

// The idea of a mind map each conversation works on, as its session said it or the user corrected it:
// the maps draw the sessions at work on their ideas, and the live view names the idea of each session

/** @typedef {{ map: string, idea: string }} Work */

export const works = {
	/** @type {Record<string, Work>} */
	of: {},
	// What shows them, told after any change of an idea or of which sessions work
	/** @type {(() => void)[]} */
	shown: [],
	// Shows a session in the live view, set by that view
	/** @type {(conversation: string) => void} */
	open: () => {},
};

export function tellWorks() {
	for (const show of works.shown) show();
}

/** @param {Record<string, Work>} all */
export function setWorks(all) {
	works.of = all;
	tellWorks();
}

/** @param {Protocol.ToClient.Working} message */
export function onWork({ conversation, map, idea }) {
	if (map) works.of[conversation] = { map, idea };
	else delete works.of[conversation];
	tellWorks();
}

/**
 * The sessions that work on a map now, by the idea each one said
 * @param {string} map
 * @returns {Map<string, string[]>}
 */
export function workersOn(map) {
	const found = new Map();
	for (const [conversation, work] of Object.entries(works.of)) {
		if (work.map === map && isBusy(conversation)) found.set(work.idea, [...(found.get(work.idea) || []), conversation]);
	}
	return found;
}

// Says which idea a conversation works on, none without a map
export function link(conversation, map = "", idea = "") {
	return send({ kind: "work", conversation, map, idea });
}
