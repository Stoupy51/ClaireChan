// @ts-check

import { state } from "./state.js";
import { element } from "./dom.js";
import { t } from "./i18n.js";
import { describe } from "./steps.js";
import { showTasks } from "./tasks.js";
import { compact } from "./usage.js";

// The line under a working conversation: the time since the request, the tokens written, its steps, the background commands
// and sister sessions running, what it does now

/** @param {number} seconds */
export function clock(seconds) {
	const total = Math.max(0, Math.floor(seconds));
	if (total < 60) return `${total}s`;
	if (total < 3600) return `${Math.floor(total / 60)}m ${total % 60}s`;
	return `${Math.floor(total / 3600)}h ${Math.floor((total % 3600) / 60)}m`;
}

/** @param {string} id */
function line(id) {
	const events = state.events.get(id) || [];
	const turn = events.slice(events.map((event) => event.kind).lastIndexOf("prompt"));
	if (!turn.length) return "";
	const steps = turn.filter((event) => event.kind === "tool").length;
	const { tokens, tasks } = state.live[id] || { tokens: 0, tasks: 0 };
	const sisters = [...state.conversations.values()].filter((conversation) => conversation.child === "running").length;
	const last = turn.at(-1);
	return [
		clock(Date.now() / 1000 - turn[0].at),
		tokens && t("progressTokens", compact.format(tokens)),
		steps && t(steps > 1 ? "progressSteps" : "progressStep", steps),
		tasks && t(tasks > 1 ? "progressTasks" : "progressTask", tasks),
		sisters && t(sisters > 1 ? "progressSisters" : "progressSister", sisters),
		last.kind === "tool" ? describe(last.tool, last.input) : t("progressThinking"),
	].filter(Boolean).join(" \u00b7 ");
}

// A press on it lists the background commands
/** @param {string} id */
export function progress(id) {
	const button = element("button", "progress", line(id));
	button.onclick = () => showTasks(id);
	return button;
}

setInterval(() => {
	const node = document.querySelector(".typing .progress");
	if (node && state.current) node.textContent = line(state.current);
}, 1000);
