// @ts-check

import { $, PHONE, element } from "../dom.js";
import { inline } from "../markdown.js";
import { source } from "../attachments.js";
import { LOCALE, t } from "../i18n.js";
import { above, branch, commit, depth, editAll, idea, kids, map, shown } from "./model.js";
import { layout } from "./layout.js";
import { drawLines } from "./lines.js";
import { editIdea } from "./edit.js";
import { openFile, playable } from "./details.js";

// The map on screen: an element per shown idea, kept between renders and measured again only when its text or look changed,
// lines drawn in an SVG under them, and the sheet holding both moved and scaled as a whole by the gestures

const LIGHT = new Set(["yellow", "lime", "teal", "sky", "orange", "white"]);
const NAMED = new Set(["blue", "purple", "pink", "red", "orange", "yellow", "lime", "green", "teal", "sky", "white", "gray", "dark"]);
const HEX = /^#[0-9a-f]{6}$/i;
const icon = (/** @type {string} */ paths) => `<svg viewBox="0 0 24 24" aria-hidden="true">${paths}</svg>`;
const NOTE_ICON = icon('<path d="M5 6h14M5 12h14M5 18h9"/>');
const COMMENT_ICON = icon('<path d="M20 12a7 7 0 0 1-7 7H5l1.6-3A7 7 0 1 1 20 12z"/>');
const FILE_ICON = icon('<path d="M19 11l-7.5 7.5a4.5 4.5 0 0 1-6.4-6.4L13 4.2a3 3 0 0 1 4.3 4.3L9.6 16a1.5 1.5 0 0 1-2.1-2.1l6.8-6.8"/>');
const PLAY_ICON = icon('<path d="M8 5l11 7-11 7z"/>');
const MIN_SCALE = 0.15;
const MAX_SCALE = 3;
// Under it, a finger that aims at an idea would press the small buttons on it
const FAR_SCALE = 0.65;
// How fast the view glides to where a zoom sends it: it covers 63% of the way in this time, 95% in three times it
const GLIDE_MS = 70;

export const board = {
	// The selected ideas, the last one picked being the one the toolbar and the keys follow
	selected: "",
	/** @type {Set<string>} */
	picked: new Set(),
	// The selected connection, by the idea it starts from and its place among those of that idea
	/** @type {{ from: string, index: number } | null} */
	link: null,
	// What the screen shows, and where it glides to
	scale: 1,
	x: 0,
	y: 0,
	aim: { x: 0, y: 0, scale: 1 },
	/** @type {Map<string, HTMLElement>} */
	nodes: new Map(),
	/** @type {Map<string, { w: number, h: number }>} */
	sizes: new Map(),
	signatures: new Map(),
	/** @type {Map<string, import("./layout.js").Place>} */
	places: new Map(),
	found: new Set(),
	// The ideas a slide of a presentation shows, the others fading, null outside of one
	/** @type {Set<string> | null} */
	slide: null,
};

// A hidden idea measures 0 by 0, so each tells its size again once shown, as when a font or its picture arrives
const resized = new ResizeObserver((entries) => {
	for (const { target } of entries) measure(/** @type {HTMLElement} */ (target));
	relayout();
});

// A size already known outlives a hidden board, which may show again before the observer sees it hidden
/** @param {HTMLElement} node */
function measure(node) {
	const { id } = node.dataset;
	if (node.offsetWidth || !board.sizes.has(id)) board.sizes.set(id, { w: node.offsetWidth, h: node.offsetHeight });
}

// The color an idea shows: its own, else that of the nearest idea above it that has one
export const colorOf = (id) => [id, ...above(id)].map((each) => idea(each).color).find(Boolean) || "";

export function cssColor(name) {
	if (NAMED.has(name)) return `var(--map-${name})`;
	return HEX.test(name) ? name : "var(--muted)";
}

// Dark text on a light fill, white on the others
function ink(name) {
	if (!HEX.test(name)) return LIGHT.has(name) ? "#1d1b1a" : "#fff";
	const [r, g, b] = [1, 3, 5].map((start) => parseInt(name.slice(start, start + 2), 16));
	return 0.299 * r + 0.587 * g + 0.114 * b > 160 ? "#1d1b1a" : "#fff";
}

// Its shape, given by its depth unless the user picked one: the root a dark box, its branches pills, the rest plain text,
// those the user colored filled boxes
function shapeOf(id) {
	const { shape, color } = idea(id);
	if (shape) return shape;
	const level = depth(id);
	if (!level) return "root";
	if (level === 1) return "pill";
	return color ? "rounded" : "plain";
}

export function render() {
	const { theme = "", font = "" } = idea(map.root) || {};
	if ($("map-area").dataset.theme !== theme || $("sheet").dataset.font !== font) {
		$("map-area").dataset.theme = theme;
		$("sheet").dataset.font = font;
		board.signatures.clear();
	}
	const visible = map.root ? [map.root] : [];
	for (let index = 0; index < visible.length; index++) visible.push(...shown(visible[index]));
	const kept = new Set(visible);
	for (const [id, node] of board.nodes) {
		if (kept.has(id)) continue;
		node.remove();
		resized.unobserve(node);
		board.nodes.delete(id);
		board.sizes.delete(id);
		board.signatures.delete(id);
	}

	const changed = [];
	for (const id of visible) {
		// What moves or recolors an idea leaves its size as it is
		const signature = JSON.stringify([{ ...idea(id), parent: "", color: "", side: "", at: null, links: [] }, shapeOf(id), kids(id).length, depth(id) < 2]);
		if (!board.nodes.has(id)) {
			const node = element("div", "idea");
			node.dataset.id = id;
			$("ideas").append(node);
			resized.observe(node);
			board.nodes.set(id, node);
		}
		const node = board.nodes.get(id);
		if (board.signatures.get(id) !== signature) {
			fill(node, id);
			board.signatures.set(id, signature);
			changed.push(id);
		}
		tint(node, id);
		node.dataset.shape = shapeOf(id);
		node.classList.toggle("selected", board.picked.has(id));
		node.classList.toggle("found", board.found.has(id));
		node.classList.toggle("faded", Boolean(board.slide) && !board.slide.has(id));
	}
	// Measured at once, for what reads the places right after
	for (const id of changed) measure(board.nodes.get(id));
	relayout();
}

/** @param {HTMLElement} node */
export function tint(node, id) {
	const color = colorOf(id);
	node.style.setProperty("--c", cssColor(color));
	node.style.setProperty("--ink", ink(color));
}

// Places the ideas again without rebuilding them, as when one is resized
export function relayout() {
	board.places = map.root ? layout(board.sizes) : new Map();
	for (const [id, place] of board.places) {
		const node = board.nodes.get(id);
		node.style.transform = `translate(${place.x}px, ${place.y}px)`;
		node.dataset.side = place.side < 0 ? "left" : "right";
	}
	drawLines();
	placeTools();
}

function fill(node, id) {
	const { image, note, collapsed, width } = idea(id);
	node.replaceChildren(element("span", "resize"));
	node.style.maxWidth = width ? `${width}px` : "";
	if (image) {
		const picture = element("img", "idea-image");
		picture.alt = "";
		picture.draggable = false;
		// Told even when the observer is not: the picture may be back before it sees the idea without one
		picture.onload = () => {
			measure(node);
			relayout();
		};
		source(image).then((url) => { picture.src = url; }, () => {});
		node.append(picture);
	}
	node.append(...content(id));
	if (note) {
		const badge = element("button", "idea-note");
		badge.type = "button";
		badge.innerHTML = NOTE_ICON;
		badge.onclick = () => editIdea(id, "details");
		node.append(badge);
	}
	if (kids(id).length && depth(id)) {
		const fold = element("button", "idea-fold", collapsed ? String(branch(id).length - 1) : "");
		fold.type = "button";
		fold.onclick = () => commit([{ op: "edit", id, collapsed: !idea(id).collapsed }]);
		node.append(fold);
	}
}

// The text of an idea with its task box and icons, then what it carries, as the board and the outline both show them
/** @returns {HTMLElement[]} */
export function content(id) {
	const { title, icons, task, due, comments = [], files = [] } = idea(id);
	const text = element("div", "idea-text");
	if (task) {
		const box = element("button", "idea-task", task === "done" ? "\u2713" : "");
		box.type = "button";
		box.setAttribute("role", "checkbox");
		box.ariaChecked = String(task === "done");
		box.ariaLabel = t("mapTaskDone");
		box.onclick = () => editAll([id], { task: idea(id).task === "done" ? "todo" : "done" });
		text.append(box);
	}
	if (icons) text.append(element("span", "idea-icons", icons));
	const words = element("span", "idea-words");
	title.split("\n").forEach((line, index) => {
		if (index) words.append(element("br"));
		inline(words, line);
	});
	text.append(words);

	const marks = element("div", "idea-marks");
	const mark = (svg, label, act) => {
		const badge = element("button", "idea-mark");
		badge.type = "button";
		badge.innerHTML = svg;
		badge.append(label);
		badge.onclick = act;
		marks.append(badge);
		return badge;
	};
	if (due) mark("", dueLabel(due), () => editIdea(id, "details")).dataset.due = task === "done" ? "done" : dueState(due);
	if (comments.length) mark(COMMENT_ICON, String(comments.length), () => editIdea(id, "details"));
	for (const file of files.filter(playable)) mark(PLAY_ICON, file.name, () => openFile(file));
	const others = files.filter((file) => !playable(file));
	if (others.length) mark(FILE_ICON, others.length === 1 ? others[0].name : String(others.length), () => (others.length === 1 ? openFile(others[0]) : editIdea(id, "details")));
	return marks.childElementCount ? [text, marks] : [text];
}

const dueLabel = (/** @type {string} */ due) => new Date(`${due}T00:00`).toLocaleDateString(LOCALE, { weekday: "short", day: "numeric", month: "short" });

/** @param {string} due */
function dueState(due) {
	const now = new Date();
	const today = [now.getFullYear(), now.getMonth() + 1, now.getDate()].map((part) => String(part).padStart(2, "0")).join("-");
	if (due === today) return "today";
	return due < today ? "late" : "later";
}

// View

function applyView() {
	$("sheet").style.transform = `translate(${board.x}px, ${board.y}px) scale(${board.scale})`;
	$("sheet").classList.toggle("far", board.scale < FAR_SCALE);
	$("map-zoom-level").textContent = `${Math.round(board.aim.scale * 100)}%`;
	placeTools();
}

let frame = 0;
let lastFrame = 0;

// Every zoom glides: x, y and the scale each cover the same share of their way per frame, which keeps the point
// a zoom was aimed at still on the screen all along
function glide() {
	frame ||= requestAnimationFrame(step);
}

function step(now) {
	const share = 1 - Math.exp(-(lastFrame ? now - lastFrame : 16) / GLIDE_MS);
	const { aim } = board;
	const arrived = Math.abs(aim.scale - board.scale) < 0.001 && Math.abs(aim.x - board.x) < 0.5 && Math.abs(aim.y - board.y) < 0.5;
	for (const key of /** @type {const} */ (["x", "y", "scale"])) board[key] = arrived ? aim[key] : board[key] + (aim[key] - board[key]) * share;
	applyView();
	lastFrame = arrived ? 0 : now;
	frame = arrived ? 0 : requestAnimationFrame(step);
}

// Puts the view at once where a finger or the mouse holds it, stopping a glide
/** @param {{ x: number, y: number, scale: number }} view */
export function hold(view = board) {
	cancelAnimationFrame(frame);
	frame = lastFrame = 0;
	board.aim = { x: view.x, y: view.y, scale: view.scale };
	Object.assign(board, board.aim);
	applyView();
}

export function center(id) {
	const place = board.places.get(id);
	if (!place) return;
	const { width, height } = $("board").getBoundingClientRect();
	const { scale } = board.aim;
	board.aim = { x: width / 2 - (place.x + place.w / 2) * scale, y: height / 2 - (place.y + place.h / 2) * scale, scale };
	glide();
}

// Shows a selected idea that went out of the screen, moving the map as little as it takes
export function reveal(id) {
	const place = board.places.get(id);
	if (!place) return;
	const { width, height } = $("board").getBoundingClientRect();
	const margin = 40;
	const { x, y, scale } = board.aim;
	const [left, top] = [place.x * scale + x, place.y * scale + y];
	const [right, bottom] = [left + place.w * scale, top + place.h * scale];
	const [dx, dy] = [Math.max(0, margin - left) - Math.max(0, right - width + margin), Math.max(0, margin - top) - Math.max(0, bottom - height + margin)];
	if (!dx && !dy) return;
	board.aim = { x: x + dx, y: y + dy, scale };
	glide();
}

// Shows ideas as large as the screen holds them, the whole map unless told which, up to `largest` times their size
export function fit(ids = [...board.places.keys()], largest = 1) {
	const places = ids.map((id) => board.places.get(id)).filter(Boolean);
	if (!places.length) return;
	const [left, top] = [Math.min(...places.map((p) => p.x)), Math.min(...places.map((p) => p.y))];
	const [right, bottom] = [Math.max(...places.map((p) => p.x + p.w)), Math.max(...places.map((p) => p.y + p.h))];
	const { width, height } = $("board").getBoundingClientRect();
	const scale = Math.min(largest, Math.max(MIN_SCALE, Math.min(width / (right - left + 60), height / (bottom - top + 60))));
	board.aim = { x: width / 2 - ((left + right) / 2) * scale, y: height / 2 - ((top + bottom) / 2) * scale, scale };
	glide();
}

// The view scaled by `factor` around a point of the board, which stays where it is on the screen
export function scaled(view, factor, cx, cy) {
	const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * factor));
	return { x: cx - (cx - view.x) * (scale / view.scale), y: cy - (cy - view.y) * (scale / view.scale), scale };
}

export function zoom(factor, cx = $("board").clientWidth / 2, cy = $("board").clientHeight / 2) {
	board.aim = scaled(board.aim, factor, cx, cy);
	glide();
}

// A point of the screen on the sheet, where the root's middle is 0, 0
export function onSheet(clientX, clientY) {
	const { left, top } = $("board").getBoundingClientRect();
	return [(clientX - left - board.x) / board.scale, (clientY - top - board.y) / board.scale];
}

// What the toolbar and the panel follow, in pixels of the board: the selected idea, or the label of the selected connection
function anchor() {
	const place = board.places.get(board.selected);
	if (place) return [(place.x + place.w / 2) * board.scale + board.x, place.y * board.scale + board.y, (place.y + place.h) * board.scale + board.y];
	const line = board.link && $("links").querySelector(".map-link.selected");
	if (!line) return null;
	// Under the middle of the line, which its panel then leaves in view
	const [box, { left, top }] = [line.getBoundingClientRect(), $("board").getBoundingClientRect()];
	const middle = box.top + box.height / 2 - top;
	return [box.left + box.width / 2 - left, middle - 12, middle + 12];
}

// The toolbar of the selected idea floats above it on a wide screen; a phone and the outline dock it at the bottom, as the stylesheet says
export function placeTools() {
	const tools = $("map-tools");
	const at = anchor();
	const docked = PHONE.matches || !$("map-outline").hidden;
	tools.classList.toggle("docked", docked);
	tools.hidden = !docked && !board.places.has(board.selected);
	const panel = $("map-style");
	const { clientWidth: width, clientHeight: height } = $("board");
	const across = (node, x) => Math.round(Math.max(8, Math.min(x - node.offsetWidth / 2, width - node.offsetWidth - 8)));
	// An idea at the top of the board has its toolbar under it
	const under = Boolean(at) && at[1] < tools.offsetHeight + 22;
	if (at && !docked) {
		tools.style.setProperty("--x", `${across(tools, at[0])}px`);
		tools.style.setProperty("--y", `${Math.round(under ? at[2] + 14 : at[1] - 14 - tools.offsetHeight)}px`);
	}
	if (panel.hidden) return;

	// The panel opens above the idea and its toolbar, or under them, where it scrolls when neither side holds it whole
	const [x, top, bottom] = docked || !at || panel.dataset.panel === "theme" ? [width / 2, height, height] : at;
	const room = tools.hidden ? 0 : tools.offsetHeight + 14;
	const over = Math.min(top, height) - 12 - (under ? 0 : room);
	const below = Math.max(bottom, 0) + 12 + (under ? room : 0);
	const tall = panel.scrollHeight + 2;
	const above = tall <= over - 8 || over >= height - below;
	panel.style.maxHeight = `${Math.round(above ? over - 8 : height - below - 8)}px`;
	panel.style.left = `${across(panel, x)}px`;
	panel.style.top = `${Math.round(above ? Math.max(8, over - tall) : below)}px`;
}

