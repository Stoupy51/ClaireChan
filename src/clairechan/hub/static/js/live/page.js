// @ts-check

import { load, save, state } from "../state.js";
import { $ } from "../dom.js";
import { t } from "../i18n.js";
import { send } from "../hub.js";
import { isBusy, showPage } from "../conversations.js";
import { drawBoard, fly, sessionAt, wireBoard } from "./board.js";
import { groups } from "./cards.js";
import { drawColumn, flash } from "./column.js";
import { drawDream } from "./dream.js";
import { drawJournal } from "./journal.js";
import { follow, redraw, refresh, view } from "./model.js";
import { drawPanel } from "./panel.js";
import { tellWorks, works } from "./works.js";

// The live page: the sessions that work or just did, spread as a mind map or in a column, the panel of the one picked
// or else of what happened lately, and the dream of the night as a scene of its own

const SHAPE_KEY = "claire.liveShape";
// How often the times the page shows are told again
const TICK_MS = 20_000;
// Under this width, the page holds too little of the spread map to read its cards
const NARROW = 760;

const shown = {
	// The session whose panel is open
	selected: "",
	// Whether what happened lately shows, which the panel of a session covers
	journal: false,
	/** @type {"sessions" | "dream"} */
	scene: "sessions",
	// The shape the user picked, none until then: a narrow page then shows the column
	shape: "",
};

export function wireLive() {
	shown.shape = load(SHAPE_KEY);
	view.changed = draw;
	works.open = showLive;
	wireBoard(press);
	$("live-column").onclick = (event) => press(event.target);
	$("live-column").onkeydown = (event) => {
		if (event.key === "Enter" || event.key === " ") press(event.target);
	};
	$("close-live").onclick = () => showPage("");
	$("live-activity").onclick = () => {
		shown.journal = $("live-journal").hidden;
		shown.selected = "";
		draw();
	};
	$("close-journal").onclick = () => {
		shown.journal = false;
		draw();
	};
	$("live-shape").onclick = (event) => {
		const { shape } = /** @type {HTMLElement} */ (event.target).dataset;
		if (shape !== "spread" && shape !== "column") return;
		shown.shape = shape;
		save(SHAPE_KEY, shape);
		draw();
	};
	$("live-scene").onclick = (event) => {
		const { scene } = /** @type {HTMLElement} */ (event.target).dataset;
		if (scene !== "sessions" && scene !== "dream") return;
		shown.scene = scene;
		draw();
	};
	document.addEventListener("keydown", (event) => {
		if (event.key !== "Escape" || state.page !== "live") return;
		if (!shown.selected) shown.journal = false;
		select("");
	});
	setInterval(() => { if (state.page === "live" && !document.hidden) redraw(); }, TICK_MS);
}

// Shows the page, on a session when one is given, as a press on the session drawn on an idea of a map gives it
export function showLive(session = "") {
	showPage("live");
	shown.selected = session;
	if (session) shown.scene = "sessions";
	draw();
	refresh(0);
}

/**
 * A press on the sessions: the cross of a card takes its session out of the view, the rest of it opens its panel
 * @param {EventTarget | null} target
 */
function press(target) {
	const session = sessionAt(target);
	if (/** @type {Element | null} */ (target)?.closest(".live-dismiss")) send({ kind: "dismiss", conversation: session });
	else select(session);
}

/** @param {string} session */
function select(session) {
	shown.selected = session;
	if (session) shown.scene = view.sessions.get(session)?.dream ? "dream" : "sessions";
	draw();
}

/**
 * Follows a step or a change of a conversation, which changes the sessions that work even while another page shows
 * @param {string} id
 * @param {Record<string, any>} event
 */
export function followLive(id, event) {
	const worked = isBusy(id);
	// Whether it works is known once the page took the event
	queueMicrotask(() => { if (isBusy(id) !== worked) tellWorks(); });
	follow(id, event);
}

// The page that was away reads the view again
export function onLiveHello() {
	if (state.page === "live") refresh(0);
}

/** @param {import("./model.js").Moment[]} fresh The moments that just happened */
function draw(fresh = []) {
	if (state.page !== "live") return;
	const now = Date.now() / 1000;
	const sorted = groups();
	const members = sorted.flatMap((group) => group.members);
	const dream = members.filter((member) => member.session.dream).sort((a, b) => (b.session.since || 0) - (a.session.since || 0))[0];
	if (!dream) shown.scene = "sessions";
	if (!view.sessions.has(shown.selected)) shown.selected = "";

	const working = members.filter((member) => member.status === "work" || member.status === "ask").length;
	const asking = members.filter((member) => member.status === "ask").length;
	$("live-count").textContent = [working ? t("liveWorking", working) : "", asking ? t("liveAsking", asking) : ""].filter(Boolean).join(", ");
	$("live-count").classList.toggle("asking", asking > 0);
	/** @type {HTMLElement} */ ($("live-scene").querySelector('[data-scene="dream"]')).hidden = !dream;
	const shape = shown.shape || ($("live").clientWidth < NARROW ? "column" : "spread");
	for (const button of $("live-scene").querySelectorAll("button")) button.setAttribute("aria-pressed", String(button.dataset.scene === shown.scene));
	for (const button of $("live-shape").querySelectorAll("button")) button.setAttribute("aria-pressed", String(button.dataset.shape === shape));

	const dreaming = shown.scene === "dream";
	const spread = !dreaming && shape === "spread";
	$("live").dataset.shape = dreaming ? "dream" : shape;
	$("live-dream").hidden = !dreaming;
	$("live-board").hidden = $("live-zoom").hidden = !spread || !members.length;
	$("live-column").hidden = dreaming || spread || !members.length;
	$("live-shape").hidden = dreaming;
	$("live-empty").hidden = dreaming || members.length > 0;
	if (dreaming) drawDream(dream.session, now);
	else if (spread) drawBoard(sorted, now, shown.selected);
	else drawColumn(sorted, now, shown.selected);

	const hues = new Map(members.map((member) => [member.id, member.hue]));
	for (const moment of fresh) {
		if (moment.kind !== "message" || dreaming) continue;
		if (spread) fly(moment.conversation, moment.to, hues.get(moment.conversation) || "gray");
		else flash(moment.conversation, moment.to);
	}
	drawPanel(dreaming ? "" : shown.selected, now, () => select(""));
	const journal = shown.journal && (dreaming || !shown.selected);
	$("live-journal").hidden = !journal;
	$("live-activity").setAttribute("aria-expanded", String(journal));
	if (journal) drawJournal(hues, select);
}
