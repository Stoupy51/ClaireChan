// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { t, when } from "../i18n.js";
import { open } from "../conversations.js";
import { cssColor } from "../maps/view.js";
import { key, view } from "./model.js";

// What happened lately, a line each, the last first: a session that started, asked something or ended its turn, and what
// one wrote to another. Whoever looked away reads there what the map only showed as it happened

const TEXTS = { started: "liveStarted", asked: "liveAsked", ended: "liveEnded", failed: "liveFailed" };

let drawn = "";

/** @param {string} id @param {string} [name] The name its message gave a session the hub does not have */
const named = (id, name) => state.conversations.get(id)?.title || name || t("liveSomeone");

/**
 * @param {Map<string, string>} hues The color of each session shown, by its conversation
 * @param {(session: string) => void} select
 */
export function drawJournal(hues, select) {
	const list = $("live-events");
	const { moments } = view;
	const signature = `${moments.length} ${moments.length ? key(moments.at(-1)) : ""} ${hues.size}`;
	if (signature === drawn) return;
	const known = new Set([...list.children].map((node) => /** @type {HTMLElement} */ (node).dataset.moment));
	const { scrollTop, scrollHeight } = list;
	drawn = signature;
	if (!moments.length) return list.replaceChildren(element("p", "live-note", t("liveQuiet")));

	list.replaceChildren(...[...moments].reverse().map((moment) => {
		const told = moment.kind === "message"
			? t("liveWrote", named(moment.conversation, moment.name), named(moment.to, moment.to_name))
			: t(TEXTS[moment.kind], named(moment.conversation));
		const about = view.sessions.has(moment.conversation) ? moment.conversation : moment.to || moment.conversation;
		const line = element("button", "live-event");
		line.type = "button";
		line.dataset.moment = key(moment);
		line.dataset.kind = moment.refused ? "failed" : moment.kind;
		line.classList.toggle("fresh", Boolean(known.size) && !known.has(key(moment)));
		line.style.setProperty("--c", hues.has(about) ? cssColor(hues.get(about)) : "var(--muted)");
		line.title = [told, moment.refused || moment.text].filter(Boolean).join("\n");
		line.disabled = !view.sessions.has(about) && !state.conversations.has(about);
		line.onclick = () => view.sessions.has(about) ? select(about) : open(about);

		const time = element("time", "", when(moment.at));
		time.dateTime = new Date(moment.at * 1000).toISOString();
		const text = element("span", "live-event-text");
		text.append(element("strong", "", told), ` ${moment.text?.split("\n")[0] ?? ""}`);
		line.append(time, element("span", "live-event-dot"), text);
		return line;
	}));
	// What the user reads stays in place while newer lines come above it
	if (scrollTop) list.scrollTop = scrollTop + list.scrollHeight - scrollHeight;
}
