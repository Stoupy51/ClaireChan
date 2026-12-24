// @ts-check

import { element } from "../dom.js";
import { t, when } from "../i18n.js";
import { cssColor, ink } from "../maps/view.js";
import { stageOf } from "./dream.js";
import { facts, lasting, view } from "./model.js";

// A session as a card: its name, since when, what it does now, how far its steps are, its model and its machine.
// The spread map and the column both show these, grouped by the project each session works in

/** @typedef {import("./model.js").Facts & { session: import("./model.js").Session }} Shown */
/** @typedef {{ project: string, hue: string, members: Shown[] }} Group */

const RANK = { ask: 0, work: 1, failed: 2, done: 3 };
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
	card.append(head, element("p", "live-now"), element("div", "live-bar"), foot);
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
	const age = running ? lasting(now - (shown.session.since || now)) : shown.ended ? t(shown.status === "failed" ? "liveFailedAt" : "liveEndedAt", when(shown.ended)) : "";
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
