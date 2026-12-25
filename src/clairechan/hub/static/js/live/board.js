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
const TO_CARDS = 84;
// How far a branch goes level from each of its ends
const LEVEL = 40;
// The width of a branch no session works at the end of. One that leads to work is as much wider as the work that goes through it
const WIRE = 3;
const WIDEST = 11;
// The lights that run along a branch to a session at work: a light for so many pixels, and how many it covers in a second
const APART = 260;
const SPEED = 330;
// How long what a session just did takes to go up a branch, from its card to its project, then to the root
const UP_MS = 650;
const LETTER = '<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="3" y="6" width="18" height="12" rx="2.5"/><path d="M3.5 8l8.5 6 8.5-6"/></svg>';

const sheet = { x: 0, y: 0, scale: 1, aim: { x: 0, y: 0, scale: 1 } };
const port = viewport(sheet, () => $("live-board"), () => {
	$("live-sheet").style.transform = `translate(${sheet.x}px, ${sheet.y}px) scale(${sheet.scale})`;
	$("live-zoom-level").textContent = `${Math.round(sheet.aim.scale * 100)}%`;
	// Seen from afar, the branches and the signs of the cards keep some of the size they would lose
	$("live-sheet").style.setProperty("--near", Math.min(2, Math.max(1, 0.8 / sheet.scale)).toFixed(1));
});

/** @type {Map<string, HTMLElement>} */
const cards = new Map();
/** @type {Map<string, HTMLElement>} */
const pills = new Map();
/** @typedef {{ path: SVGPathElement, run: HTMLElement, way: Keyframe[] }} Edge A branch, what runs along it, and the places it goes through */
/** @type {Map<string, Edge>} */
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
		// Nothing runs on a map that does not show
		for (const light of $("live-runs").getAnimations({ subtree: true })) surface.clientWidth ? light.play() : light.pause();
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
	fitted = laid();
}

// What the map holds, which changes as a session comes, goes, or ends and shrinks to a line
const laid = () => [...places].map(([id, { h }]) => `${id} ${h}`).join();

/**
 * A branch from a point to another, which leaves and arrives level
 * @param {string} key
 * @param {number[]} ends The start and the end, as x and y each
 * @param {number} side 1 to the right of the root, -1 to its left
 * @param {string} hue
 * @param {number} load How much work goes through it, 0 when no session works at its end
 */
function edge(key, [sx, sy, ex, ey], side, hue, load) {
	const made = edges.get(key) || { path: document.createElementNS(SVG, "path"), run: element("div", "live-run"), way: [] };
	edges.set(key, made);
	const { path, run } = made;
	const d = `M${sx} ${sy}C${sx + side * LEVEL} ${sy} ${ex - side * LEVEL} ${ey} ${ex} ${ey}`;
	path.style.stroke = cssColor(hue);
	tint(run, hue);
	// To the pixel: a width that changed at each tool call would have the map painted again each time
	for (const part of [path, run]) part.style.setProperty("--w", `${Math.min(WIDEST, Math.round(WIRE + load))}px`);
	path.classList.toggle("flow", load > 0);
	path.dataset.kept = "1";
	if (!path.isConnected) $("live-lines").append(path);
	if (!run.isConnected) $("live-runs").append(run);

	// The lights go on through a render: they start over only on a branch that moved, began to work or stopped
	const lit = load > 0 && !STILL.matches ? d : "";
	path.setAttribute("d", d);
	if (run.dataset.lit === lit) return;
	run.dataset.lit = lit;
	run.replaceChildren();
	if (!lit) return;
	made.way = ride([sx, sy, ex, ey], side);
	const length = Math.hypot(ex - sx, ey - sy);
	const count = Math.max(1, Math.round(length / APART));
	const duration = Math.max(900, (length / SPEED) * 1000);
	for (let place = 0; place < count; place += 1) {
		run.appendChild(element("i", "live-light")).animate(made.way, { duration, iterations: Infinity, delay: (-duration * place) / count });
	}
}

/**
 * The places along a branch, as the frames of what runs on it. The browser goes through them on the graphics card,
 * where a dash that moves along the path would have it paint the whole map at each frame
 * @param {number[]} ends
 * @param {number} side
 * @returns {Keyframe[]}
 */
function ride([sx, sy, ex, ey], side) {
	const [leaves, arrives] = [sx + side * LEVEL, ex - side * LEVEL];
	return Array.from({ length: 25 }, (_, index) => {
		const t = index / 24;
		const u = 1 - t;
		const x = u ** 3 * sx + 3 * u * u * t * leaves + 3 * u * t * t * arrives + t ** 3 * ex;
		const y = u * u * (u + 3 * t) * sy + t * t * (t + 3 * u) * ey;
		const dx = u * u * (leaves - sx) + 2 * u * t * (arrives - leaves) + t * t * (ex - arrives);
		const dy = 2 * u * t * (ey - sy);
		// Turned from the side the branch goes to, so that the angle never jumps by a whole turn between two frames
		const angle = Math.atan2(dy * side, dx * side) + (side < 0 ? Math.PI : 0);
		// Dark in the bend of each end, which a straight light would stick out of
		const opacity = Math.min(1, Math.max(0, 8 * Math.min(t, u) - 0.8));
		return { transform: `translate(${x.toFixed(1)}px, ${y.toFixed(1)}px) rotate(${angle.toFixed(3)}rad)`, opacity };
	});
}

/**
 * What a session just did goes up from its card to its project, then to the root
 * @param {string} session
 * @param {string} project
 */
function report(session, project) {
	[`card ${session}`, `pill ${project}`].forEach((key, leg) => {
		const { run, way } = edges.get(key);
		const spark = run.appendChild(element("i", "live-spark"));
		const going = spark.animate(way, { duration: UP_MS, delay: leg * UP_MS, direction: "reverse", easing: "ease-in-out", fill: "backwards" });
		going.onfinish = () => spark.remove();
	});
}

/** @param {import("./cards.js").Shown} member */
const atWork = ({ status }) => status === "work" || status === "ask";

/**
 * How much work goes to a session, which widens its branch: 0 once its turn ended, else more as its turn calls tools
 * @param {import("./cards.js").Shown} member
 */
const loadOf = (member) => (atWork(member) ? 1 + Math.log2(1 + (member.session.tools || 0)) / 2 : 0);

/**
 * @param {import("./cards.js").Group[]} shown
 * @param {number} now In seconds since 1970
 * @param {string} selected
 */
export function drawBoard(shown, now, selected) {
	const nodes = $("live-nodes");
	const root = /** @type {HTMLElement} */ (nodes.querySelector(".live-root")) || nodes.appendChild(element("div", "live-root", t("liveRoot")));
	prune(cards, shown);
	/** @type {[string, string][]} The sessions that just called a tool, each with its project */
	const stepped = [];
	for (const [project, pill] of pills) {
		if (shown.some((group) => group.project === project)) continue;
		pill.remove();
		pills.delete(project);
	}
	for (const group of shown) {
		if (!pills.has(group.project)) pills.set(group.project, nodes.appendChild(element("div", "live-pill", group.project)));
		tint(pills.get(group.project), group.hue);
		for (const member of group.members) {
			const before = cards.get(member.id)?.dataset.call;
			const made = card(cards, member, now);
			if (before !== undefined && before !== made.dataset.call && atWork(member)) stepped.push([member.id, group.project]);
			made.classList.toggle("selected", member.id === selected);
			if (!made.isConnected) nodes.append(made);
		}
	}

	// A project goes to the side that holds less, so that the map stays level
	const [first] = cards.values();
	const w = first?.offsetWidth || 0;
	const high = new Map([...cards].map(([id, node]) => [id, node.offsetHeight]));
	const tall = (/** @type {import("./cards.js").Group} */ group) => group.members.reduce((sum, { id }) => sum + high.get(id) + GAP, -GAP);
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
	for (const { path } of edges.values()) path.dataset.kept = "";
	for (const side of [1, -1]) {
		const widest = Math.max(0, ...sides[side].map((group) => pills.get(group.project).offsetWidth));
		const cardsAt = side * (half + TO_PILL + widest + TO_CARDS);
		let top = -(heights[side] - BETWEEN) / 2;
		for (const group of sides[side]) {
			const pill = pills.get(group.project);
			const [px, py] = [side * (half + TO_PILL), top + tall(group) / 2];
			pill.style.transform = `translate(${side > 0 ? px : px - pill.offsetWidth}px, ${py - pill.offsetHeight / 2}px)`;
			edge(`pill ${group.project}`, [side * half, 0, px, py], side, group.hue, group.members.reduce((sum, member) => sum + loadOf(member), 0));
			for (const member of group.members) {
				const h = high.get(member.id);
				cards.get(member.id).dataset.side = side > 0 ? "left" : "right";
				const place = { x: side > 0 ? cardsAt : cardsAt - w, y: top, w, h };
				places.set(member.id, place);
				cards.get(member.id).style.transform = `translate(${place.x}px, ${place.y}px)`;
				edge(`card ${member.id}`, [px + side * pill.offsetWidth, py, cardsAt, top + h / 2], side, group.hue, loadOf(member));
				top += h + GAP;
			}
			top += BETWEEN - GAP;
		}
	}
	for (const [key, { path, run }] of edges) {
		if (path.dataset.kept) continue;
		path.remove();
		run.remove();
		edges.delete(key);
	}
	if (!STILL.matches) for (const [session, project] of stepped) report(session, project);
	if (!moved && !selected && fitted !== laid()) fit();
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
