// @ts-check

import { element } from "./dom.js";
import { t } from "./i18n.js";

/** @param {string} message
 * @param {string} [initial]
 * @returns {Promise<string | null>}
 */
export function ask(message, initial) {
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

	const cancel = element("button", "", t("cancel"));
	cancel.type = "button";
	cancel.onclick = () => dialog.close();
	const accept = element("button", "", initial === undefined ? t("yes") : "OK");
	accept.type = "submit";
	accept.value = "accept";
	const actions = element("div");
	actions.append(cancel, accept);
	form.append(actions);
	dialog.append(form);
	document.body.append(dialog);
	dialog.showModal();
	if (initial !== undefined) input.select();

	return new Promise(resolve => {
		dialog.onclose = () => {
			dialog.remove();
			resolve(dialog.returnValue === "accept" ? input.value : null);
		};
	});
}

export async function confirmAction(message) {
	return await ask(message) !== null;
}
