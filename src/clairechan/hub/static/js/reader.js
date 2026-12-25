// @ts-check

import { addText, element } from "./dom.js";
import { t } from "./i18n.js";
import { load, save } from "./state.js";

// A page a session wrote, read in the hub, in a frame that reaches neither the hub nor the network. It may tell the hub two things
// with `parent.postMessage`: `{ keep: text }`, which its address holds after `#kept=` the next time it opens,
// and `{ answer: text }`, which closes it and goes in the message box, for the user to send

const MAX_KEPT = 100_000;

/**
 * @param {string} url
 * @param {string} name
 * @param {string} path
 */
export function read(url, name, path) {
	const key = `page:${path}`;
	const dialog = element("dialog", "player reader");
	dialog.ariaLabel = name;
	const frame = element("iframe");
	frame.title = name;
	frame.setAttribute("sandbox", "allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox");
	frame.allow = "clipboard-write";
	frame.src = `${url}#kept=${encodeURIComponent(load(key))}`;
	const form = element("form");
	form.method = "dialog";
	form.append(element("span", "", name), element("button", "", t("close")));
	dialog.append(form, frame);

	const onMessage = (/** @type {MessageEvent} */ { source, data }) => {
		if (source !== frame.contentWindow) return;
		if (typeof data?.keep === "string" && data.keep.length <= MAX_KEPT) save(key, data.keep);
		if (typeof data?.answer !== "string") return;
		dialog.close();
		addText(data.answer);
	};
	addEventListener("message", onMessage);
	dialog.onclose = () => {
		removeEventListener("message", onMessage);
		dialog.remove();
	};
	document.body.append(dialog);
	dialog.showModal();
}
