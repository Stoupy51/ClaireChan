// @ts-check

import { state } from "./state.js";
import { $ } from "./dom.js";
import { t } from "./i18n.js";
import { isBusy } from "./conversations.js";

// How a prompt opens, the same in the thread and on its machine, which names the files of its pictures and cuts it
const opening = (/** @type {string} */ text) => [...text.split("(pictures: ")[0].trim().replace(/\s+/g, " ")].slice(0, 80).join("");

// Marks in the open thread the prompts Claude Code keeps for later in its turn, the latest of those that read the same
export function markWaiting() {
	const thread = $("thread");
	for (const node of thread.querySelectorAll("[data-waiting]")) node.removeAttribute("data-waiting");
	const waiting = isBusy(state.current) ? (state.live[state.current]?.waiting || []).map(opening) : [];
	const history = state.events.get(state.current) || [];
	for (let index = history.length - 1; waiting.length && index >= 0; index--) {
		const event = history[index];
		const found = event.kind === "prompt" ? waiting.lastIndexOf(opening(event.text || "")) : -1;
		if (found < 0) continue;
		waiting.splice(found, 1);
		const node = thread.querySelector(`[data-event="${event.id}"]`);
		// A folded card shows its summary alone
		(node?.querySelector("summary") || node)?.setAttribute("data-waiting", t("notRead"));
	}
}
