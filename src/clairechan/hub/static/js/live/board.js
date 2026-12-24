// @ts-check

import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { pinched, viewport, wireWheel } from "../viewport.js";
import { cssColor } from "../maps/view.js";
import { STILL, card, prune, tint } from "./cards.js";

// The sessions spread as a mind map: the root, a pill per project on either side of it, then the cards of its sessions.
// It moves and zooms as a mind map does, and a message between two sessions flies from one card to the other

const SVG = "http://www.w3.org/2000/svg";
// How far a finger or the mouse goes before a press moves the map
const SLOP = 6;
// The room between two cards of a project, between two projects, from the root to a pill and from a pill to its cards
const GAP = 14;
const BETWEEN = 34;
const TO_PILL = 72;
const TO_CARDS = 48;
const LETTER = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="6" width="18" height="12" rx="2.5"/><path d="M3.5 8l8.5 6 8.5-6"/></svg>';

const sheet = { x: 0, y: 0, scale: 1, aim: { x: 0, y: 0, scale: 1 } };
const port = viewport(sheet, () => $("live-board"), () => {
	$("live-sheet").style.transform = `translate(${sheet.x}px, ${sheet.y}px) scale(${sheet.scale})`;
	$("live-zoom-level").textContent = `${Math.round(sheet.aim.scale * 100)}%`;
});

/** @type {Map<string, HTMLElement>} */
const cards = new Map();
/** @type {Map<string, HTMLElement>} */
const pills = new Map();
/** @type {Map<string, SVGPathElement>} */
const edges = new Map();
/** @type {Map<string, { x: number, y: number, w: number, h: number }>} Where each card lies on the sheet, by session */
const places = new Map();
// Whether the user moved the map, which then stays where they left it
let moved = false;
// The sessions the map last showed whole, none before it ever did
let fitted = "";
// The session picked, which the map keeps in view at the size it has
let picked = "";

/** @param {(target: EventTarget | null) => void} press Told what a press that did not move the map lands on */
export function wireBoard(press) {
	const surface = $("live-board");
	/** @type {Map<number, import("../viewport.js").Point>} */
	const pointers = new Map();
	let start = { x: 0, y: 0, viewX: 0, viewY: 0 };
	let apart = 0;
	let dragged = false;
	surface.addEventListener("pointerdown", (event) => {
		surface.setPointerCapture(event.pointerId);
		port.hold();
		pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
		const [a, b] = [...pointers.values()];
		apart = b ? Math.hypot(a.x - b.x, a.y - b.y) : 0;
		start = { x: event.clientX, y: event.clientY, viewX: sheet.x, viewY: sheet.y };
		dragged = Boolean(b);
	});
	surface.addEventListener("pointermove", (event) => {
		if (!pointers.has(event.pointerId)) return;
		pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
		const [a, b] = [...pointers.values()];
		if (b) {
			port.hold(pinched(sheet, a, b, apart, surface.getBoundingClientRect()));
			apart = Math.hypot(a.x - b.x, a.y - b.y);
		} else if (dragged || Math.hypot(a.x - start.x, a.y - start.y) >= SLOP) {
			dragged = true;
			port.hold({ x: start.viewX + a.x - start.x, y: start.viewY + a.y - start.y, scale: sheet.scale });
		}
		moved ||= dragged;
	});
	const up = (/** @type {PointerEvent} */ event) => {
		if (!pointers.delete(event.pointerId)) return;
		const [left] = [...pointers.values()];
		// The finger that stays after a pinch moves the map from where it is
		if (left) start = { ...left, viewX: sheet.x, viewY: sheet.y };
		else if (!dragged && event.type === "pointerup") press(document.elementFromPoint(event.clientX, event.clientY));
	};
	surface.addEventListener("pointerup", up);
	surface.addEventListener("pointercancel", up);
	surface.addEventListener("keydown", (event) => {
		if (event.key === "Enter" || event.key === " ") press(event.target);
	});
	surface.addEventListener("wheel", () => { moved = true; }, { passive: true });
	wireWheel(surface, sheet, port);
	// The panel of a session takes room from the map: its card stays in view, and the cards keep their size
	new ResizeObserver(() => {
		if (places.has(picked)) port.reveal(places.get(picked));
		else if (!moved) fit();
	}).observe(surface);

	const zoom = (/** @type {number} */ factor) => () => {
		moved = true;
		port.zoom(factor);
	};
	$("live-zoom-in").onclick = zoom(1.2);
	$("live-zoom-out").onclick = zoom(1 / 1.2);
	$("live-fit").onclick = fit;
}

/**
 * The session of the card an element belongs to, none outside of the cards
 * @param {EventTarget | null} target
 */
export const sessionAt = (target) => /** @type {HTMLElement | null} */ (/** @type {Element | null} */ (target)?.closest("[data-session]"))?.dataset.session || "";

// Shows every card, which the map does again as sessions come and go until the user moves it
function fit() {
	moved = false;
	if (!places.size || !$("live-board").clientWidth) return;

	// The switches float on its top, and the zoom on its top or its bottom
	const area = $("live-board").getBoundingClientRect();
	const [switches, zoom] = [".live-switches", "#live-zoom"].map((floating) => document.querySelector(floating).getBoundingClientRect());
	const low = zoom.top > area.top + area.height / 2;
	const covered = { top: Math.max(switches.bottom, low ? 0 : zoom.bottom) - area.top, bottom: low ? area.bottom - zoom.top : 0 };
	port.show([...places.values()], 1, covered);

	// The first time, the map is there at once
	if (!fitted) port.hold(sheet.aim);
	fitted = [...places.keys()].join();
}

/**
 * A branch from a point to another, which leaves and arrives level
 * @param {string} key
 * @param {number[]} ends The start and the end, as x and y each
 * @param {number} side 1 to the right of the root, -1 to its left
 * @param {string} hue
 * @param {boolean} flowing Whether a session works at its end
 */
function edge(key, [sx, sy, ex, ey], side, hue, flowing) {
	const path = edges.get(key) || document.createElementNS(SVG, "path");
	edges.set(key, path);
	path.setAttribute("d", `M${sx} ${sy}C${sx + side * 40} ${sy} ${ex - side * 40} ${ey} ${ex} ${ey}`);
	path.style.stroke = cssColor(hue);
	path.classList.toggle("flow", flowing);
	path.dataset.kept = "1";
	if (!path.isConnected) $("live-lines").append(path);
}

/**
 * @param {import("./cards.js").Group[]} shown
 * @param {number} now In seconds since 1970
 * @param {string} selected
 */
export function drawBoard(shown, now, selected) {
	const nodes = $("live-nodes");
	const root = /** @type {HTMLElement} */ (nodes.querySelector(".live-root")) || nodes.appendChild(element("div", "live-root", t("liveRoot")));
	prune(cards, shown);
	for (const [project, pill] of pills) {
		if (shown.some((group) => group.project === project)) continue;
		pill.remove();
		pills.delete(project);
	}
	for (const group of shown) {
		if (!pills.has(group.project)) pills.set(group.project, nodes.appendChild(element("div", "live-pill", group.project)));
		tint(pills.get(group.project), group.hue);
		for (const member of group.members) {
			const made = card(cards, member, now);
			made.classList.toggle("selected", member.id === selected);
			if (!made.isConnected) nodes.append(made);
		}
	}

	// A project goes to the side that holds less, so that the map stays level
	const [first] = cards.values();
	const [w, h] = first ? [first.offsetWidth, first.offsetHeight] : [0, 0];
	const tall = (/** @type {import("./cards.js").Group} */ group) => group.members.length * (h + GAP) - GAP;
	/** @type {Record<number, import("./cards.js").Group[]>} */
	const sides = { [-1]: [], 1: [] };
	const heights = { [-1]: 0, 1: 0 };
	for (const group of shown) {
		const side = heights[1] <= heights[-1] ? 1 : -1;
		sides[side].push(group);
		heights[side] += tall(group) + BETWEEN;
	}

	const half = root.offsetWidth / 2;
	root.style.transform = `translate(${-half}px, ${-root.offsetHeight / 2}px)`;
	places.clear();
	for (const path of edges.values()) path.dataset.kept = "";
	for (const side of [1, -1]) {
		const widest = Math.max(0, ...sides[side].map((group) => pills.get(group.project).offsetWidth));
		const cardsAt = side * (half + TO_PILL + widest + TO_CARDS);
		let top = -(heights[side] - BETWEEN) / 2;
		for (const group of sides[side]) {
			const pill = pills.get(group.project);
			const [px, py] = [side * (half + TO_PILL), top + tall(group) / 2];
			pill.style.transform = `translate(${side > 0 ? px : px - pill.offsetWidth}px, ${py - pill.offsetHeight / 2}px)`;
			edge(`pill ${group.project}`, [side * half, 0, px, py], side, group.hue, group.members.some((member) => member.status !== "done" && member.status !== "failed"));
			for (const member of group.members) {
				const place = { x: side > 0 ? cardsAt : cardsAt - w, y: top, w, h };
				places.set(member.id, place);
				cards.get(member.id).style.transform = `translate(${place.x}px, ${place.y}px)`;
				edge(`card ${member.id}`, [px + side * pill.offsetWidth, py, cardsAt, top + h / 2], side, group.hue, member.status === "work" || member.status === "ask");
				top += h + GAP;
			}
			top += BETWEEN - GAP;
		}
	}
	for (const [key, path] of edges) {
		if (path.dataset.kept) continue;
		path.remove();
		edges.delete(key);
	}
	if (!moved && !selected && fitted !== [...places.keys()].join()) fit();
	if (selected !== picked && places.has(selected)) port.reveal(places.get(selected));
	picked = selected;
}

/**
 * A letter flies from the card of a session to the card of the one it wrote to
 * @param {string} from
 * @param {string} to
 * @param {string} hue
 */
export function fly(from, to, hue) {
	const [a, b] = [places.get(from), places.get(to)];
	if (!a || !b || STILL.matches) return;
	const [x1, y1, x2, y2] = [a.x + a.w / 2, a.y + a.h / 2, b.x + b.w / 2, b.y + b.h / 2];
	// The way bows to one side, so that it crosses neither card nor the branches between them
	const way = `M${x1} ${y1}Q${(x1 + x2) / 2 - (y2 - y1) * 0.22} ${(y1 + y2) / 2 + (x2 - x1) * 0.22} ${x2} ${y2}`;
	const trail = document.createElementNS(SVG, "path");
	trail.setAttribute("d", way);
	trail.setAttribute("pathLength", "1");
	trail.setAttribute("class", "live-trail");
	trail.style.stroke = cssColor(hue);
	const letter = element("div", "live-letter");
	letter.innerHTML = LETTER;
	letter.style.offsetPath = `path("${way}")`;
	tint(letter, hue);
	letter.addEventListener("animationend", () => {
		letter.remove();
		trail.remove();
	}, { once: true });
	$("live-lines").append(trail);
	$("live-nodes").append(letter);
}
