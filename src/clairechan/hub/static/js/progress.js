// @ts-check

import { state } from "./state.js";
import { element } from "./dom.js";
import { t } from "./i18n.js";
import { isChild } from "./conversations.js";
import { send } from "./hub.js";
import { describe } from "./steps.js";
import { showTasks } from "./tasks.js";
import { notice } from "./thread.js";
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

// The tools of Claude Code whose call it can leave to run in the background, which Codex's `shell` is not
const BACKGROUND_TOOLS = new Set(["Bash", "PowerShell", "Agent", "Task"]);
// A shorter call ends before its button could be pressed
const BACKGROUND_AFTER_S = 3;

// The call the turn waits for, when it may go on in the background. A sister session has no terminal open to be asked in
/** @param {string} id */
function waited(id) {
	const last = state.events.get(id)?.at(-1);
	const able = last?.kind === "tool" && BACKGROUND_TOOLS.has(last.tool) && !last.input?.run_in_background && !isChild(id);
	return able && last.id !== state.backgrounded && Date.now() / 1000 - last.at >= BACKGROUND_AFTER_S ? last : null;
}

/** @param {Record<string, any>} last */
function activity(last) {
	if (last.kind === "tool" && last.id !== state.backgrounded) return describe(last.tool, last.input);
	return t(last.kind === "prompt" && last.text?.startsWith("/compact") ? "progressCompacting" : "progressThinking");
}

/** @param {string} id */
function line(id) {
	const events = state.events.get(id) || [];
	const opening = (state.childDrafts.get(id) || []).find((draft) => draft.opens);
	const turn = opening ? [{ ...opening, kind: "prompt" }] : events.slice(events.map((event) => event.kind).lastIndexOf("prompt"));
	if (!turn.length) return "";
	const steps = turn.filter((event) => event.kind === "tool").length;
	const { tokens, tasks } = state.live[id] || { tokens: 0, tasks: 0 };
	const sisters = [...state.conversations.values()].filter((conversation) => conversation.child === "running").length;
	return [
		clock(Date.now() / 1000 - turn[0].at),
		// Until its first step, the tokens told are those of the turn before
		turn.length > 1 && tokens && t("progressTokens", compact.format(tokens)),
		steps && t(steps > 1 ? "progressSteps" : "progressStep", steps),
		tasks && t(tasks > 1 ? "progressTasks" : "progressTask", tasks),
		sisters && t(sisters > 1 ? "progressSisters" : "progressSister", sisters),
		activity(turn.at(-1)),
	].filter(Boolean).join(" \u00b7 ");
}

// A press on it lists the background commands
/** @param {string} id */
export function progress(id) {
	const button = element("button", "progress", line(id));
	button.onclick = () => showTasks(id);
	return button;
}

// Beside it, leaves the call the turn waits for running in the background: the turn goes on, with the messages that waited for it
/** @param {string} id */
export function backgroundButton(id) {
	const button = element("button", "to-background", t("runInBackground"));
	button.type = "button";
	button.title = t("runInBackgroundTitle");
	button.hidden = !waited(id);
	button.onclick = () => {
		if (!send({ kind: "background", conversation: id })) return notice(t("noConnection"));
		state.backgrounded = waited(id)?.id;
		tick();
	};
	return button;
}

function tick() {
	const node = document.querySelector(".typing .progress");
	if (!node || !state.current) return;
	node.textContent = line(state.current);
	/** @type {HTMLButtonElement} */
	const button = document.querySelector(".typing .to-background");
	button.hidden = !waited(state.current);
}
setInterval(tick, 1000);
