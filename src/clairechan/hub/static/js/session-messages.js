// @ts-check

import { element } from "./dom.js";
import { hubText, stamp, t } from "./i18n.js";
import { api, reason } from "./hub.js";
import { rich } from "./markdown.js";
import { open } from "./conversations.js";
import { state } from "./state.js";

// The messages a conversation and the other sessions sent one another, which the hub reads in their histories

const SENDERS = /SendMessage|tell_assistant/;

let shown = { id: "", refresh: () => {} };

/** @param {string} id */
export function showMessages(id) {
	const dialog = element("dialog", "tasks-dialog");
	dialog.ariaLabel = t("sessionMessages");
	const note = element("p", "", t("loading"));
	const list = element("div", "exchanges");
	const close = element("button", "", t("close"));
	close.onclick = () => dialog.close();
	dialog.append(element("h1", "", t("sessionMessages")), note, list, close);
	let asked = 0;

	const refresh = async () => {
		const request = ++asked;
		try {
			const messages = await (await api(`/api/conversations/${encodeURIComponent(id)}/messages`)).json();
			if (request !== asked || !dialog.isConnected) return;
			const atEnd = list.scrollHeight - list.scrollTop - list.clientHeight < 8;
			note.textContent = messages.length ? "" : t("noSessionMessages");
			list.replaceChildren(...messages.flatMap((message) => exchange(message, message.sender === id, dialog)));
			if (atEnd) list.scrollTop = list.scrollHeight;
		} catch (error) {
			if (request === asked) note.textContent = hubText(reason(error));
		}
	};
	dialog.onclose = () => {
		shown = { id: "", refresh: () => {} };
		dialog.remove();
	};
	document.body.append(dialog);
	dialog.showModal();
	shown = { id, refresh };
	refresh();
}

// Reads the open list again once its conversation sends or receives a message, or learns that one did not leave
export function followMessages(id, event) {
	if (id === shown.id && (event.kind === "prompt" || event.failed || SENDERS.test(event.tool ?? ""))) shown.refresh();
}

// A message under the name of the session at its other end, which opens its conversation when the hub has it
function exchange(message, sent, dialog) {
	const [other, name] = sent ? [message.receiver, message.receiver_name] : [message.sender, message.sender_name];
	const label = name ? t(sent ? "toSession" : "fromSession", name) : t(sent ? "toAnotherSession" : "fromAnotherSession");
	const session = element(state.conversations.has(other) ? "button" : "span", "peer", label);
	if (session instanceof HTMLButtonElement) {
		session.onclick = () => {
			dialog.close();
			open(other);
		};
	}

	const head = element("div", `exchange${sent ? " sent" : ""}`);
	head.append(session, stamp(message.at));
	const parts = [head, rich(element("div", sent ? "msg mine" : "msg got"), message.text)];
	if (message.refused) parts.push(element("div", "exchange sent refused", t("messageRefused", message.refused)));
	return parts;
}
