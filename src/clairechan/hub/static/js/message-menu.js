// @ts-check

import { $, element, grow } from "./dom.js";
import { t } from "./i18n.js";
import { api } from "./hub.js";
import { attach, shrink } from "./attachments.js";
import { prompt } from "./conversations.js";
import { notice } from "./thread.js";

// The sheet a long press on a message you sent opens: copy it, send it again, or take it back into the composer

// The pictures of a sent message as the hub named them, read back
const picturesOf = (names) => Promise.all(names.map(async (name) => (await api(`/api/images/${encodeURIComponent(name)}`)).blob()));

async function sendAgain(text, names) {
	const pictures = await Promise.all((await picturesOf(names)).map(shrink));
	prompt(text, pictures.map(({ type, data }) => ({ type, data })));
}

// Added below what is already being written, which stays
async function takeBack(text, names) {
	const field = /** @type {HTMLTextAreaElement} */ ($("text"));
	field.value = [field.value, text].filter(Boolean).join("\n");
	grow();
	field.focus();
	attach(await picturesOf(names));
}

// A finger held still on `node` opens the menu of its message, timed here as Safari tells no long press.
// A right click keeps the menu of the browser
export function wireMessageMenu(node, text, names = []) {
	let timer = 0;
	let from = { clientX: 0, clientY: 0 };
	const drop = () => clearTimeout(timer);
	node.addEventListener("touchstart", (event) => {
		drop();
		from = event.touches[0];
		if (event.touches.length === 1) timer = window.setTimeout(openSheet, 500, text, names);
	}, { passive: true });
	node.addEventListener("touchmove", ({ touches: [{ clientX, clientY }] }) => {
		if (Math.hypot(clientX - from.clientX, clientY - from.clientY) > 10) drop();
	}, { passive: true });
	node.addEventListener("touchend", drop);
	node.addEventListener("touchcancel", drop);
	node.oncontextmenu = (event) => /** @type {PointerEvent} */ (event).pointerType === "mouse";
}

function openSheet(text, names) {
	const sheet = element("dialog", "sheet");
	const choice = (label, act) => {
		const row = element("button", "menu-item", label);
		row.type = "button";
		row.onclick = async () => {
			sheet.close();
			try {
				await act();
			} catch {
				notice(t("noConnection"));
			}
		};
		return row;
	};
	sheet.append(
		choice(t("copy"), () => navigator.clipboard.writeText(text)),
		choice(t("sendAgain"), () => sendAgain(text, names)),
		choice(t("takeBack"), () => takeBack(text, names)),
	);
	sheet.onclose = () => sheet.remove();
	document.body.append(sheet);
	sheet.showModal();
}

