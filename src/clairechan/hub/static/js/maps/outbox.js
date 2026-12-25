// @ts-check

import { load, save } from "../state.js";
import { api, reason } from "../hub.js";

// What this device holds of the maps: the changes it made that the hub does not have yet, sent one batch after another
// so that the hub makes them in their order, and each map as it last showed it. Both survive a closed page

/** @typedef {{ map: string, batch: string, changes: import("./model.js").Change[] }} Batch */

const PREFIX = "claire.map-";
const UNSENT = `${PREFIX}unsent.`;
const KEPT = `${PREFIX}kept.`;
const LIST = `${PREFIX}list`;
// Out of the storage of the changes, which it would fill
const SKETCHES = `${PREFIX}sketches`;
const RETRY_MS = 3000;
// A network that swallows a request never answers it: the batch is sent again, which the hub makes once
const TIMEOUT_MS = 20_000;
// What the hub answers to a batch it will never make: the others wait for it to be back
const REFUSALS = new Set([400, 404, 409, 413]);

const stored = (/** @type {string} */ prefix) => {
	try { return Object.keys(localStorage).filter((key) => key.startsWith(prefix)).sort(); } catch { return []; }
};

/** @type {(Batch & { key: string })[]} */
const waiting = stored(UNSENT).map((key) => ({ ...JSON.parse(load(key)), key }));
// The batches this device sent, whose echo from the hub it already shows
export const sent = new Set(waiting.map(({ batch }) => batch));
/** @type {(map: string, why: string) => void} */
let onRefused = () => {};
/** @type {Promise<void> | null} */
let sending = null;
let retry = 0;
let last = 0;

/** @param {(map: string, why: string) => void} refused Told of each batch the hub refused, which is dropped */
export function wireOutbox(refused) {
	onRefused = refused;
}

/** @param {string} map @returns {Batch[]} */
export const unsent = (map) => waiting.filter((each) => each.map === map);

/** @param {Batch} batch */
export function post(batch) {
	last = Math.max(last + 1, Date.now());
	const key = `${UNSENT}${last}`;
	save(key, JSON.stringify(batch));
	waiting.push({ ...batch, key });
	sent.add(batch.batch);
	flush();
}

// Sends what waits, and ends once the hub has it all or is out of reach
export function flush() {
	if (!waiting.length) return Promise.resolve();
	sending ??= sendAll();
	return sending;
}

async function sendAll() {
	clearTimeout(retry);
	try {
		while (waiting.length) {
			const { map, batch, changes, key } = waiting[0];
			try {
				await api(`/api/maps/${map}/changes`, {
					method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ batch, changes }),
					signal: AbortSignal.timeout(TIMEOUT_MS),
				});
			} catch (error) {
				if (!REFUSALS.has(error.status)) {
					// A refused token is asked again by the pairing, after which the page connects and sends
					if (error.status !== 401) retry = setTimeout(flush, RETRY_MS);
					return;
				}
				onRefused(map, reason(error));
			}
			waiting.shift();
			save(key, "");
		}
	} finally {
		sending = null;
	}
}

/** @param {string} id @param {{ revision: number, ideas: import("./model.js").Idea[] }} map */
export function keep(id, map) {
	save(KEPT + id, JSON.stringify(map));
}

/** @param {string} id @returns {{ revision: number, ideas: import("./model.js").Idea[] } | null} */
export const kept = (id) => JSON.parse(load(KEPT + id) || "null");

/**
 * The ideas of a listed map, as much as drawing it small takes, null when neither the hub nor this device has them.
 * What this device made of the map comes first, then what it read of that revision, then what the hub has
 * @param {Protocol.ToClient.MapEntry} entry
 * @returns {Promise<{ revision: number, ideas: import("./model.js").Idea[] } | null>}
 */
export async function sketched({ id, revision }) {
	const held = kept(id);
	if (held && (held.revision >= revision || unsent(id).length)) return held;
	const path = `/api/maps/${id}/sketch`;
	const cache = await caches.open(SKETCHES);
	const last = await (await cache.match(path))?.json();
	if (last?.revision >= revision) return last;
	try {
		const response = await api(path);
		cache.put(path, response.clone()).catch(() => {});
		return await response.json();
	} catch {
		return last || held;
	}
}

/** @param {Protocol.ToClient.MapEntry[]} maps */
export function keepList(maps) {
	save(LIST, JSON.stringify(maps));
	const listed = new Set(maps.map(({ id }) => KEPT + id));
	for (const key of stored(KEPT)) if (!listed.has(key)) save(key, "");
}

/** @returns {Protocol.ToClient.MapEntry[]} */
export const keptList = () => JSON.parse(load(LIST) || "[]");

// A device signed out keeps nothing of the maps
export function forgetMaps() {
	waiting.length = 0;
	for (const key of stored(PREFIX)) save(key, "");
	caches.delete(SKETCHES);
}

