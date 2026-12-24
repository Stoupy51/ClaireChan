// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { t, when } from "../i18n.js";
import { cssColor } from "../maps/view.js";
import { key, view } from "./model.js";

// What happened lately, oldest first along the bottom of the live view: a session that started, asked something or ended
// its turn, and what one wrote to another. Whoever looked away reads there what the map only showed as it happened

const TEXTS = { started: "liveStarted", asked: "liveAsked", ended: "liveEnded", failed: "liveFailed" };

let drawn = "";

/** @param {string} id @param {string} [name] The name its message gave a session the hub does not have */
const named = (id, name) => state.conversations.get(id)?.title || name || t("liveSomeone");

/**
 * @param {Map<string, string>} hues The color of each session shown, by its conversation
 * @param {(session: string) => void} select
 */
export function drawTimeline(hues, select) {
	const strip = $("live-timeline");
	const { moments } = view;
	const signature = `${moments.length} ${moments.length ? key(moments.at(-1)) : ""} ${hues.size}`;
	if (signature === drawn) return;
	const known = new Set([...strip.children].map((node) => /** @type {HTMLElement} */ (node).dataset.moment));
	const atEnd = !drawn || strip.scrollWidth - strip.scrollLeft - strip.clientWidth < 24;
	drawn = signature;

	strip.replaceChildren(...moments.map((moment) => {
		const told = moment.kind === "message"
			? t("liveWrote", named(moment.conversation, moment.name), named(moment.to, moment.to_name))
			: t(TEXTS[moment.kind], named(moment.conversation));
		const about = view.sessions.has(moment.conversation) ? moment.conversation : moment.to || moment.conversation;
		const entry = element("button", "live-moment");
		entry.type = "button";
		entry.dataset.moment = key(moment);
		entry.dataset.kind = moment.refused ? "failed" : moment.kind;
		entry.classList.toggle("fresh", Boolean(known.size) && !known.has(key(moment)));
		entry.style.setProperty("--c", hues.has(about) ? cssColor(hues.get(about)) : "var(--muted)");
		entry.title = [told, moment.refused || moment.text].filter(Boolean).join("\n");
		entry.disabled = !view.sessions.has(about);
		entry.onclick = () => select(about);
		const time = element("time", "", when(moment.at));
		time.dateTime = new Date(moment.at * 1000).toISOString();
		entry.append(time, element("span", "live-moment-dot"), element("span", "live-moment-text", told));
		if (moment.text) entry.append(element("span", "live-moment-more", moment.text.split("\n")[0]));
		return entry;
	}));
	strip.hidden = !moments.length;
	if (atEnd) strip.scrollLeft = strip.scrollWidth;
}
