// @ts-check

import { $, PHONE, element } from "../dom.js";
import { inline } from "../markdown.js";
import { source, view } from "../attachments.js";
import { branch, commit, depth, idea, kids, map, shown, siblings } from "./model.js";
import { layout } from "./layout.js";
import { editIdea, select } from "./edit.js";

// The map on screen: an element per shown idea, kept between renders and measured again only when its text or look changed,
// lines drawn in an SVG under them, and the sheet holding both moved and scaled as a whole by the gestures

const LIGHT = new Set(["yellow", "lime", "teal", "sky", "orange", "white"]);
const NAMED = new Set(["blue", "purple", "pink", "red", "orange", "yellow", "lime", "green", "teal", "sky", "white", "gray", "dark"]);
const HEX = /^#[0-9a-f]{6}$/i;
const SVG = "http://www.w3.org/2000/svg";
const NOTE_ICON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M5 6h14M5 12h14M5 18h9"/></svg>';
// How far a finger or the mouse goes before a press becomes a pan or a drag, and how long a finger rests to drag an idea
const SLOP = 6;
const HOLD_MS = 380;
const MIN_WIDTH = 40;
const MAX_WIDTH = 800;
const MIN_SCALE = 0.15;
const MAX_SCALE = 3;
// How fast the view glides to where a zoom sends it: it covers 63% of the way in this time, 95% in three times it
const GLIDE_MS = 70;

export const board = {
	selected: "",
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
	/** @type {Map<string, { x: number, y: number, w: number, h: number, side: number }>} */
	places: new Map(),
	found: new Set(),
};

// The color an idea shows: its own, else that of the nearest idea above it that has one
export function colorOf(id) {
	for (let at = id; at; at = idea(at).parent) if (idea(at).color) return idea(at).color;
	return "";
}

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
	const visible = map.root ? [map.root] : [];
	for (let index = 0; index < visible.length; index++) visible.push(...shown(visible[index]));
	const kept = new Set(visible);
	for (const [id, node] of board.nodes) {
		if (kept.has(id)) continue;
		node.remove();
		board.nodes.delete(id);
		board.sizes.delete(id);
		board.signatures.delete(id);
	}

	const changed = [];
	for (const id of visible) {
		const { title, image, note, collapsed, width } = idea(id);
		const signature = JSON.stringify([title, image, Boolean(note), shapeOf(id), kids(id).length, collapsed, depth(id) < 2, width]);
		if (!board.nodes.has(id)) {
			const node = element("div", "idea");
			node.dataset.id = id;
			$("ideas").append(node);
			board.nodes.set(id, node);
		}
		const node = board.nodes.get(id);
		if (board.signatures.get(id) !== signature) {
			fill(node, id);
			board.signatures.set(id, signature);
			changed.push(id);
		}
		const color = colorOf(id);
		node.style.setProperty("--c", cssColor(color));
		node.style.setProperty("--ink", ink(color));
		node.dataset.shape = shapeOf(id);
		node.classList.toggle("selected", id === board.selected);
		node.classList.toggle("found", board.found.has(id));
	}
	for (const id of changed) board.sizes.set(id, { w: board.nodes.get(id).offsetWidth, h: board.nodes.get(id).offsetHeight });
	relayout();
}

// Places the ideas again without rebuilding them, as when a picture finished loading
export function relayout() {
	board.places = map.root ? layout(board.sizes) : new Map();
	for (const [id, place] of board.places) {
		const node = board.nodes.get(id);
		node.style.transform = `translate(${place.x}px, ${place.y}px)`;
		node.dataset.side = place.side < 0 ? "left" : "right";
	}
	drawLinks();
	placeTools();
}

function fill(node, id) {
	const { title, image, note, collapsed, width } = idea(id);
	node.replaceChildren(element("span", "resize"));
	node.style.maxWidth = width ? `${width}px` : "";
	if (image) {
		const picture = element("img", "idea-image");
		picture.alt = "";
		picture.draggable = false;
		picture.onload = () => {
			board.sizes.set(id, { w: node.offsetWidth, h: node.offsetHeight });
			relayout();
		};
		source(image).then((url) => { picture.src = url; }, () => {});
		node.append(picture);
	}
	const text = element("div", "idea-text");
	title.split("\n").forEach((line, index) => {
		if (index) text.append(element("br"));
		inline(text, line);
	});
	node.append(text);
	if (note) {
		const badge = element("button", "idea-note");
		badge.type = "button";
		badge.innerHTML = NOTE_ICON;
		badge.onclick = () => editIdea(id, "note");
		node.append(badge);
	}
	if (kids(id).length && depth(id)) {
		const fold = element("button", "idea-fold", collapsed ? String(branch(id).length - 1) : "");
		fold.type = "button";
		fold.onclick = () => commit([{ op: "edit", id, collapsed: !idea(id).collapsed }]);
		node.append(fold);
	}
}

function drawLinks() {
	const links = $("links");
	links.replaceChildren();
	for (const [id, from] of board.places) {
		for (const child of shown(id)) {
			const to = board.places.get(child);
			const side = to.side;
			const path = document.createElementNS(SVG, "path");
			const [sx, sy] = [side > 0 ? from.x + from.w : from.x, from.y + from.h / 2];
			const [ex, ey] = [side > 0 ? to.x : to.x + to.w, to.y + to.h / 2];
			path.setAttribute("d", from.side ? elbow(sx, sy, ex, ey, side) : `M${sx} ${sy}C${sx + side * 36} ${sy} ${ex - side * 36} ${ey} ${ex} ${ey}`);
			path.style.stroke = cssColor(colorOf(child));
			if (!from.side) path.classList.add("trunk");
			links.append(path);
		}
	}
}

// A line out of the parent, down its trunk, and into the child with a rounded corner, as MindMeister draws them
function elbow(sx, sy, ex, ey, side) {
	const trunk = sx + side * 16;
	if (Math.abs(ey - sy) < 1) return `M${sx} ${sy}H${ex}`;
	const turn = Math.sign(ey - sy);
	const radius = Math.min(12, Math.abs(ey - sy), Math.abs(ex - trunk));
	return `M${sx} ${sy}H${trunk}V${ey - turn * radius}Q${trunk} ${ey} ${trunk + side * radius} ${ey}H${ex}`;
}

// View

function applyView() {
	$("sheet").style.transform = `translate(${board.x}px, ${board.y}px) scale(${board.scale})`;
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

export function fit() {
	const places = [...board.places.values()];
	if (!places.length) return;
	const [left, top] = [Math.min(...places.map((p) => p.x)), Math.min(...places.map((p) => p.y))];
	const [right, bottom] = [Math.max(...places.map((p) => p.x + p.w)), Math.max(...places.map((p) => p.y + p.h))];
	const { width, height } = $("board").getBoundingClientRect();
	const scale = Math.min(1, Math.max(MIN_SCALE, Math.min(width / (right - left + 60), height / (bottom - top + 60))));
	board.aim = { x: width / 2 - ((left + right) / 2) * scale, y: height / 2 - ((top + bottom) / 2) * scale, scale };
	glide();
}

// The view scaled by `factor` around a point of the board, which stays where it is on the screen
function scaled(view, factor, cx, cy) {
	const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * factor));
	return { x: cx - (cx - view.x) * (scale / view.scale), y: cy - (cy - view.y) * (scale / view.scale), scale };
}

export function zoom(factor, cx = $("board").clientWidth / 2, cy = $("board").clientHeight / 2) {
	board.aim = scaled(board.aim, factor, cx, cy);
	glide();
}

// The toolbar of the selected idea floats above it on a wide screen; a phone docks it at the bottom, as its stylesheet says
export function placeTools() {
	const tools = $("map-tools");
	const place = board.places.get(board.selected);
	const phone = PHONE.matches;
	tools.hidden = !place && !phone;
	if (!place) return;
	const [x, top, bottom] = [(place.x + place.w / 2) * board.scale + board.x, place.y * board.scale + board.y, (place.y + place.h) * board.scale + board.y];
	tools.style.setProperty("--x", `${Math.round(x)}px`);
	tools.style.setProperty("--y", `${Math.round(top)}px`);

	// The color and shape popover opens above the idea and its toolbar, or under the idea when the screen has no room above
	const style = $("map-style");
	if (style.hidden) return;
	const { clientWidth: width, clientHeight: height } = $("board");
	const above = top - 12 - (phone ? 0 : tools.offsetHeight + 14) - style.offsetHeight;
	const lowest = height - style.offsetHeight - (phone ? tools.offsetHeight + 26 : 8);
	style.style.left = `${Math.round(Math.min(Math.max(8, x - style.offsetWidth / 2), width - style.offsetWidth - 8))}px`;
	style.style.top = `${Math.round(above >= 8 ? above : Math.min(bottom + 12, lowest))}px`;
}

// Gestures: one pointer pans the map or, from an idea, selects it, drags it with the mouse, or drags it after a finger rests;
// two fingers zoom

const pointers = new Map();
let gesture = null;
// The picture just tapped, opened by the click that follows the release: a viewer opened any sooner receives that click and closes
let tapped = "";

export function wireBoard() {
	const surface = $("board");
	surface.addEventListener("pointerdown", down);
	surface.addEventListener("pointermove", move);
	surface.addEventListener("pointerup", up);
	surface.addEventListener("pointercancel", up);
	surface.addEventListener("click", () => {
		if (tapped) view(tapped);
		tapped = "";
	});
	surface.addEventListener("dblclick", (event) => {
		// The board holds the pointer, so the event's target is the board itself
		const target = document.elementFromPoint(event.clientX, event.clientY);
		const node = target?.closest(".idea");
		if (!(node instanceof HTMLElement)) return;
		if (target.classList.contains("resize")) commit([{ op: "edit", id: node.dataset.id, width: 0 }]);
		else editIdea(node.dataset.id, "title");
	});
	// The wheel zooms toward the pointer, a pinch of a trackpad too (Ctrl); a trackpad's two fingers scrolling sideways,
	// or Shift with the wheel, move the map
	surface.addEventListener("wheel", (event) => {
		event.preventDefault();
		if (event.deltaX && !event.ctrlKey) return hold({ x: board.aim.x - event.deltaX, y: board.aim.y - event.deltaY, scale: board.aim.scale });
		const rect = surface.getBoundingClientRect();
		const pixels = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? event.deltaY * 40 : event.deltaY;
		zoom(Math.exp(-pixels / 400), event.clientX - rect.left, event.clientY - rect.top);
	}, { passive: false });
}

function down(event) {
	const target = /** @type {HTMLElement} */ (event.target);
	if (target.closest("button, a, textarea")) return;
	$("board").setPointerCapture(event.pointerId);
	tapped = "";
	hold();
	pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
	clearTimeout(gesture?.timer);
	if (pointers.size === 2) {
		const [a, b] = [...pointers.values()];
		gesture = { kind: "pinch", distance: Math.hypot(a.x - b.x, a.y - b.y) };
		return;
	}
	const node = target.closest(".idea");
	const id = node instanceof HTMLElement ? node.dataset.id : "";
	if (target.classList.contains("resize")) {
		gesture = { kind: "resize", id, x: event.clientX, from: board.sizes.get(id).w, width: 0 };
		return;
	}
	gesture = { kind: id ? "press" : "pan", id, x: event.clientX, y: event.clientY, viewX: board.x, viewY: board.y, moved: false, timer: 0, mouse: event.pointerType === "mouse", picture: target.classList.contains("idea-image") };
	if (id && !gesture.mouse) gesture.timer = setTimeout(() => startDrag(gesture), HOLD_MS);
}

function move(event) {
	if (!pointers.has(event.pointerId) || !gesture) return;
	pointers.set(event.pointerId, { x: event.clientX, y: event.clientY });
	const rect = $("board").getBoundingClientRect();
	if (gesture.kind === "pinch" && pointers.size === 2) {
		const [a, b] = [...pointers.values()];
		const distance = Math.hypot(a.x - b.x, a.y - b.y);
		hold(scaled(board, distance / gesture.distance, (a.x + b.x) / 2 - rect.left, (a.y + b.y) / 2 - rect.top));
		gesture.distance = distance;
		return;
	}
	if (gesture.kind === "resize") return resize(event);
	const [dx, dy] = [event.clientX - gesture.x, event.clientY - gesture.y];
	if (!gesture.moved && Math.hypot(dx, dy) < SLOP) return;
	gesture.moved = true;
	clearTimeout(gesture.timer);
	if (gesture.kind === "press" && gesture.mouse && gesture.id !== map.root) startDrag(gesture);
	if (gesture.kind === "drag") drag(event, dx, dy, rect);
	else if (gesture.kind !== "pinch") {
		gesture.kind = "pan";
		hold({ x: gesture.viewX + dx, y: gesture.viewY + dy, scale: board.scale });
	}
}

function up(event) {
	pointers.delete(event.pointerId);
	if (!gesture) return;
	clearTimeout(gesture.timer);
	const done = gesture;
	if (pointers.size) return;
	gesture = null;
	if (done.kind === "resize") {
		if (!done.width) return;
		const node = board.nodes.get(done.id);
		node.style.width = "";
		node.style.maxWidth = `${done.width}px`;
		board.sizes.set(done.id, { w: node.offsetWidth, h: node.offsetHeight });
		relayout();
		commit([{ op: "edit", id: done.id, width: done.width }]);
	} else if (done.kind === "drag") drop(done);
	else if (done.kind === "press" && !done.moved) {
		if (done.picture) tapped = idea(done.id).image;
		if (done.id === board.selected && !done.mouse && !done.picture) editIdea(done.id, "title");
		else select(done.id);
	} else if (done.kind === "pan" && !done.moved) select("");
}

// The idea follows the handle while it is dragged, then keeps the width of its text: the width is a wrapping limit, never wider than the text
function resize(event) {
	const node = board.nodes.get(gesture.id);
	const grown = (event.clientX - gesture.x) / board.scale;
	const wanted = Math.round(Math.min(MAX_WIDTH, Math.max(MIN_WIDTH, gesture.from + grown)));
	node.style.width = "";
	node.style.maxWidth = `${wanted}px`;
	// offsetWidth rounds a fractional text width down, which would wrap the last word
	gesture.width = Math.min(wanted, node.offsetWidth + 1);
	node.style.width = `${wanted}px`;
	board.sizes.set(gesture.id, { w: node.offsetWidth, h: node.offsetHeight });
	relayout();
}

function startDrag(press) {
	if (press.id === map.root || press !== gesture) return;
	press.kind = "drag";
	press.branch = new Set(branch(press.id));
	board.nodes.get(press.id).classList.add("dragging");
	navigator.vibrate?.(15);
}

function drag(event, dx, dy, rect) {
	const place = board.places.get(gesture.id);
	board.nodes.get(gesture.id).style.transform = `translate(${place.x + dx / board.scale}px, ${place.y + dy / board.scale}px)`;
	const [mx, my] = [(event.clientX - rect.left - board.x) / board.scale, (event.clientY - rect.top - board.y) / board.scale];
	gesture.target = null;
	for (const [id, at] of board.places) {
		if (gesture.branch.has(id) || mx < at.x - 8 || mx > at.x + at.w + 8 || my < at.y - 8 || my > at.y + at.h + 8) continue;
		const share = (my - at.y) / at.h;
		gesture.target = { id, zone: id === map.root || (share > 0.3 && share < 0.7) ? "child" : share <= 0.3 ? "before" : "after", side: mx < 0 ? "left" : "right" };
	}
	for (const [id, node] of board.nodes) node.dataset.drop = gesture.target?.id === id ? gesture.target.zone : "";
}

function drop(done) {
	for (const node of board.nodes.values()) node.dataset.drop = "";
	board.nodes.get(done.id).classList.remove("dragging");
	const target = done.target;
	if (!target) {
		relayout();
		return;
	}
	const parent = target.zone === "child" ? target.id : idea(target.id).parent;
	const list = siblings(parent);
	let index = target.zone === "child" ? -1 : list.indexOf(target.id) + (target.zone === "after" ? 1 : 0);
	if (index > list.indexOf(done.id) && list.includes(done.id)) index--;
	/** @type {import("./model.js").Change[]} */
	const changes = [{ op: "move", id: done.id, parent, index }];
	const shownSide = board.places.get(target.id).side < 0 ? "left" : "right";
	if (parent === map.root) changes.push({ op: "edit", id: done.id, side: target.zone === "child" ? target.side : shownSide });
	if (target.zone === "child" && idea(parent).collapsed) changes.push({ op: "edit", id: parent, collapsed: false });
	commit(changes);
}

