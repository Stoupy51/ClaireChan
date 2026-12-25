// @ts-check

import { element } from "../dom.js";
import { t, when } from "../i18n.js";
import { cssColor, ink } from "../maps/view.js";
import { kindOf } from "../steps.js";
import { stageOf } from "./dream.js";
import { facts, lasting, view } from "./model.js";

// A session as a card: its name, since when, what it does now, how far its steps are, its model and its machine.
// The spread map and the column both show these, grouped by the project each session works in

/** @typedef {import("./model.js").Facts & { session: import("./model.js").Session }} Shown */
/** @typedef {{ project: string, hue: string, members: Shown[] }} Group */

const RANK = { ask: 0, work: 1, failed: 2, done: 3 };
// What a session does, as the round sign of its card draws it, by the kind of its last tool call. The moving part of a sign is
// an element of its own beside the drawing, which the browser then moves without painting it again
/** @type {Record<string, string>} */
const SIGNS = {
	commands: '<path d="M5.5 7.5l4.5 4.5-4.5 4.5"/>',
	edited: '<path d="M6 15.5V18h2.5L18.5 8 16 5.5z"/>',
	read: '<path d="M12 7.5c-2-1.5-5-1.5-7.5-.7v10.7c2.5-.8 5.5-.8 7.5.7 2-1.5 5-1.5 7.5-.7V6.8c-2.5-.8-5.5-.8-7.5.7zM12 7.5v10.7"/>',
	searched: '<circle cx="10.5" cy="10.5" r="5"/><path d="M14.3 14.3L19 19"/>',
	web: '<circle cx="12" cy="12" r="7"/><path d="M5 12h14M12 5c2.7 3 2.7 11 0 14M12 5c-2.7 3-2.7 11 0 14"/>',
	agents: '<circle cx="12" cy="6.5" r="2.3"/><circle cx="6.5" cy="17" r="2.3"/><circle cx="17.5" cy="17" r="2.3"/><path d="M11 8.7L7.6 14.9M13 8.7l3.4 6.2"/>',
	used: '<path d="M15.5 5.2a4 4 0 0 0-4.9 5.1L5 16v3h3l5.7-5.6a4 4 0 0 0 5.1-4.9l-2.4 2.4-2.5-.7-.7-2.5z"/>',
	ask: '<path d="M9 9.2a3 3 0 1 1 4.6 2.5c-1 .7-1.6 1.2-1.6 2.3M12 17.6v.1"/>',
	think: "",
};
export const CLOSE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
// Whether the user asked that nothing moves: what a message draws on its way then never ends, so it is not drawn
export const STILL = matchMedia("(prefers-reduced-motion: reduce)");

/**
 * The sessions of the view by project, the projects by name, and in each the sessions that work first, the last started first
 * @returns {Group[]}
 */
export function groups() {
	/** @type {Map<string, Shown[]>} */
	const found = new Map();
	for (const session of view.sessions.values()) {
		const shown = { ...facts(session), session };
		found.set(shown.project, [...(found.get(shown.project) || []), shown]);
	}
	return [...found].sort(([a], [b]) => a.localeCompare(b)).map(([project, members]) => ({
		project, hue: members[0].hue,
		members: members.sort((a, b) => RANK[a.status] - RANK[b.status] || (b.session.since || 0) - (a.session.since || 0)),
	}));
}

/**
 * The colors of a project on what shows it
 * @param {HTMLElement} node
 * @param {string} hue
 */
export function tint(node, hue) {
	node.style.setProperty("--c", cssColor(hue));
	node.style.setProperty("--ink", ink(hue));
}

/** @param {string} id */
function build(id) {
	const card = element("div", "live-card");
	card.dataset.session = id;
	card.tabIndex = 0;
	card.setAttribute("role", "button");
	// Pressed as the card is, by what holds the cards: a button of its own would take the press of the map
	const dismiss = element("span", "live-dismiss");
	dismiss.innerHTML = CLOSE;
	dismiss.tabIndex = 0;
	dismiss.setAttribute("role", "button");
	dismiss.ariaLabel = dismiss.title = t("liveDismiss");
	const head = element("div", "live-card-head");
	head.append(element("span", "live-dot"), element("strong", "live-name"), element("span", "live-age"), dismiss);
	const foot = element("div", "live-foot");
	foot.append(element("span", "live-model"), element("span", "live-steps"));
	card.append(head, element("p", "live-now"), element("div", "live-bar"), foot, element("span", "live-sign"));
	return card;
}

/**
 * The card of a session, made or brought up to date: it is kept between renders, so that what moves on it goes on
 * @param {Map<string, HTMLElement>} cards The cards its owner shows, by session
 * @param {Shown} shown
 * @param {number} now In seconds since 1970
 */
export function card(cards, shown, now) {
	const made = cards.get(shown.id) || build(shown.id);
	cards.set(shown.id, made);
	made.dataset.status = shown.status;
	made.classList.toggle("dream", Boolean(shown.session.dream));
	tint(made, shown.hue);

	const running = shown.status === "work" || shown.status === "ask";
	const age = running ? lasting(now - (shown.session.since || now)) : !shown.ended ? "" : shown.status === "failed" ? t("liveFailedAt", when(shown.ended)) : when(shown.ended);
	const doing = shown.session.dream ? stageOf(shown.session) : shown.now;
	const texts = {
		".live-name": shown.name, ".live-age": age, ".live-now": doing.replace(/\s+/g, " ").slice(0, 200),
		".live-model": shown.where, ".live-steps": shown.plan.length ? t("liveProgress", shown.done, shown.plan.length) : "",
	};
	for (const [part, text] of Object.entries(texts)) {
		const node = made.querySelector(part);
		if (node.textContent !== text) node.textContent = text;
	}

	/** @type {HTMLElement} */
	const sign = made.querySelector(".live-sign");
	const act = !running ? "" : shown.status === "ask" ? "ask" : shown.last ? kindOf(shown.last.tool, shown.last.input)[0] : "think";
	if (sign.dataset.act !== act) {
		sign.dataset.act = act;
		sign.innerHTML = act && `<svg viewBox="0 0 24 24" aria-hidden="true">${SIGNS[act]}</svg><i></i>`;
	}
	// A tool call that just came shows as it comes. The card made for a session already at work shows none
	const call = String(shown.last?.id ?? "");
	const came = made.dataset.call !== undefined && made.dataset.call !== call && running && !STILL.matches;
	made.dataset.call = call;
	if (came) {
		sign.animate({ transform: ["scale(1.3)", "none"] }, { duration: 450, easing: "cubic-bezier(0.16, 1, 0.3, 1)" });
		sign.animate({ opacity: [0.9, 0], transform: ["scale(1)", "scale(2.1)"] }, { duration: 900, easing: "ease-out", pseudoElement: "::after" });
		made.querySelector(".live-now").animate({ opacity: [0, 1], transform: ["translateY(9px)", "none"] }, { duration: 320, easing: "ease-out" });
	}

	/** @type {HTMLElement} */
	const bar = made.querySelector(".live-bar");
	const steps = shown.plan.map((step) => step.status).join();
	if (bar.dataset.steps !== steps) {
		bar.dataset.steps = steps;
		bar.replaceChildren(...shown.plan.map((step) => {
			const segment = element("i");
			segment.dataset.status = step.status;
			return segment;
		}));
	}
	return made;
}

/**
 * Drops the cards of the sessions that are shown no more
 * @param {Map<string, HTMLElement>} cards
 * @param {Group[]} shown
 */
export function prune(cards, shown) {
	const kept = new Set(shown.flatMap((group) => group.members.map((member) => member.id)));
	for (const [id, node] of cards) {
		if (kept.has(id)) continue;
		node.remove();
		cards.delete(id);
	}
}
