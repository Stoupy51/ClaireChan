// @ts-check

import { element } from "./dom.js";
import { t } from "./i18n.js";
import { load, save } from "./state.js";

const actions = [
	"delete", "mapDelete", "compactConversation", "clearConversation", "moveConversation", "changeProvider", "restartSister", "forgetDevice",
];
const skipKey = (action) => `claire.skip-confirm.${action}`;

export function confirmationSettings() {
	return actions.map(action => {
		const label = element("label", "toggle", t(action));
		const box = element("input");
		box.id = `confirm-${action}`;
		box.type = "checkbox";
		box.checked = !load(skipKey(action));
		box.onchange = () => save(skipKey(action), box.checked ? "" : "1");
		label.append(box);
		return label;
	});
}

// A press and its release both on the blurred margin of a dialog close it, as Escape does; the pairing and the note being typed stay
export function wireBackdrop() {
	const margin = (event) => {
		const dialog = event.target;
		if (!(dialog instanceof HTMLDialogElement) || dialog.matches("#pairing, .map-note")) return null;
		const { left, right, top, bottom } = dialog.getBoundingClientRect();
		const inside = event.clientX >= left && event.clientX <= right && event.clientY >= top && event.clientY <= bottom;
		return inside ? null : dialog;
	};
	let pressed = null;
	document.addEventListener("pointerdown", (event) => { pressed = margin(event); });
	document.addEventListener("click", (event) => {
		if (pressed && pressed === margin(event)) pressed.close();
		pressed = null;
	});
}

/** @param {string} message
 * @param {string} [initial]
 * @param {string} [action]
 * @returns {Promise<string | null>}
 */
export function ask(message, initial, action) {
	const dialog = element("dialog", "question-dialog");
	dialog.ariaLabel = message;
	const form = element("form");
	form.method = "dialog";
	form.append(element("p", "", message));
	const input = element("input");
	if (initial !== undefined) {
		input.ariaLabel = message;
		input.value = initial;
		input.autofocus = true;
		form.append(input);
	}

	const remember = element("input");
	if (action) {
		const label = element("label", "toggle", t("skipConfirmation"));
		remember.type = "checkbox";
		label.append(remember);
		form.append(label);
	}

	const cancel = element("button", "", t("cancel"));
	cancel.type = "button";
	cancel.onclick = () => dialog.close();
	const accept = element("button", "", initial === undefined ? t("yes") : "OK");
	accept.type = "submit";
	accept.value = "accept";
	const buttons = element("div");
	buttons.append(cancel, accept);
	form.append(buttons);
	dialog.append(form);
	document.body.append(dialog);
	dialog.showModal();
	if (initial !== undefined) input.select();

	return new Promise(resolve => {
		dialog.onclose = () => {
			dialog.remove();
			const accepted = dialog.returnValue === "accept";
			if (accepted && remember.checked) save(skipKey(action), "1");
			resolve(accepted ? input.value : null);
		};
	});
}

export async function confirmAction(message, action = "") {
	if (action && load(skipKey(action)) === "1") return true;
	return await ask(message, undefined, action) !== null;
}
