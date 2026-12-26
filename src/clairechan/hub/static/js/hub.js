// @ts-check

import { LIMITS_KEY, TOKEN_KEY, load, save, state } from "./state.js";
import { $ } from "./dom.js";
import { hubText, t } from "./i18n.js";
import { receive } from "./messages.js";
import { forgetMaps } from "./maps/outbox.js";

const RETRY_MS = [1000, 2000, 5000, 10000];

// Connection

// The socket of a previous connection, closed without the reconnection its close would schedule
function dropSocket() {
	clearTimeout(state.retry);
	const socket = state.socket;
	state.socket = null;
	if (!socket) return;
	socket.onclose = socket.onmessage = null;
	socket.close();
}

export function connect() {
	dropSocket();
	// Another tab may have renewed the token since: the stored one is the one that works
	state.token = load(TOKEN_KEY) || state.token;
	const token = state.token;
	const url = `${location.protocol === "https:" ? "wss" : "ws"}://${location.host}/ws/client?token=${encodeURIComponent(token)}`;
	const socket = new WebSocket(url);
	state.socket = socket;
	socket.onopen = () => {
		state.failures = 0;
		$("offline").hidden = true;
	};
	socket.onmessage = (message) => receive(JSON.parse(message.data));
	socket.onclose = (closing) => {
		if (closing.code === 4401 && load(TOKEN_KEY) === token) {
			forget(t("tokenRefused"));
			return;
		}
		const wait = RETRY_MS[Math.min(state.failures++, RETRY_MS.length - 1)];
		$("offline").hidden = state.failures < 2;
		$("offline").textContent = t("offline");
		state.retry = setTimeout(connect, wait);
	};
}

/** @param {Protocol.FromClient.Message} message */
export function send(message) {
	if (state.socket?.readyState === WebSocket.OPEN) {
		state.socket.send(JSON.stringify(message));
		return true;
	}
	return false;
}

// A call to the hub's API with the device's token: a refused token is forgotten, and any failure throws
export async function api(path, init = {}) {
	const token = state.token;
	const response = await fetch(path, { ...init, headers: { ...init.headers, Authorization: `Bearer ${token}` } });
	if (response.status === 401 && token === state.token) forget(t("tokenRefused"));
	if (!response.ok) {
		const why = (await response.json().catch(() => null))?.error || String(response.status);
		throw Object.assign(new Error(why), { status: response.status });
	}
	return response;
}

// A token lasts a few weeks once issued: the hub asks for a new one each day the page is used, the former one ending at once
export async function renew() {
	try {
		const { token } = await (await api("/api/token", { method: "POST" })).json();
		if (!token) return;
		state.token = token;
		save(TOKEN_KEY, token);
	} catch { /* kept until the next day it is asked */ }
}

// Signing out revokes the token on the hub too, so that a copy of it left elsewhere opens nothing
export async function signOut() {
	try { await api("/api/token", { method: "DELETE" }); } catch { /* forgotten here all the same */ }
	forgetMaps();
	forget();
}

// A page that speaks another version than the hub reloads to get the hub's own, once the composer is empty, nothing is
// being dictated and no call goes on, so that nothing typed or said is lost
export function reloadIfIdle() {
	const busy = /** @type {HTMLTextAreaElement} */ ($("text")).value.trim() || state.attachments.length || state.calling;
	if (state.outdated && !busy && !$("composer").classList.contains("dictating")) setTimeout(() => location.reload(), 500);
}

// The token is dropped, and the pairing dialog opens, saying why when the hub refused it
function forget(why = "") {
	save(TOKEN_KEY, "");
	save(LIMITS_KEY, "");
	state.limits = {};
	state.token = "";
	dropSocket();
	$("pairing-error").textContent = why;
	$("pairing-error").hidden = !why;
	/** @type {HTMLDialogElement} */
	const pairing = $("pairing");
	if (!pairing.open) pairing.showModal();
}

// What a failed call tells the user: the hub's own answer, or that it did not answer at all
export function reason(error) {
	return error instanceof TypeError ? t("hubDown") : hubText(error.message);
}
