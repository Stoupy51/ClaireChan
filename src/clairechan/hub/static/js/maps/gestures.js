// @ts-check

import { $ } from "../dom.js";
import { view } from "../attachments.js";
import { branch, commit, editAll, idea, isFloating, map, siblings } from "./model.js";
import { board, colorOf, hold, onSheet,relayout, scaled, zoom } from "./view.js";
import { addFloating, editIdea } from "./edit.js";
import { mode, pick, pickAll, pressed, select, selectLink, tops } from "./selection.js";
import { takeFiles } from "./clipboard.js";

// One pointer pans the map or, from an idea, selects it, drags the selected ideas with the mouse, or drags them after a finger
// rests; two fingers zoom; Shift draws a rectangle that selects what it touches

// How far a finger or the mouse goes before a press becomes a pan or a drag, and how long a finger rests to drag an idea
const SLOP = 6;
const HOLD_MS = 380;
// Two taps of a finger this close, in time and in pixels, on the empty board
const DOUBLE_MS = 320;
const DOUBLE_PX = 30;
const MIN_WIDTH = 40;
const MAX_WIDTH = 800;

const pointers = new Map();
let gesture = null;
// The picture just tapped, opened by the click that follows the release: a viewer opened any sooner receives that click and closes
let tapped = "";
let lastTap = { at: 0, x: 0, y: 0 };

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
		if (board.slide || target?.closest(".map-link")) return;
		const node = target?.closest(".idea");
		if (!(node instanceof HTMLElement)) addFloating(onSheet(event.clientX, event.clientY));
		else if (target.classList.contains("resize")) commit([{ op: "edit", id: node.dataset.id, width: 0 }]);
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
	surface.addEventListener("dragover", (event) => event.preventDefault());
	surface.addEventListener("drop", (event) => {
		event.preventDefault();
		const node = document.elementFromPoint(event.clientX, event.clientY)?.closest(".idea");
		takeFiles(node instanceof HTMLElement ? node.dataset.id : board.selected || map.root, [...event.dataTransfer.files]);
	});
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
	const node = board.slide ? null : target.closest(".idea");
	const id = node instanceof HTMLElement ? node.dataset.id : "";
	if (id && target.classList.contains("resize")) {
		gesture = { kind: "resize", id, x: event.clientX, from: board.sizes.get(id).w, width: 0 };
		return;
	}
	const line = target.closest(".map-link");
	gesture = {
		kind: id ? "press" : event.shiftKey && !board.slide ? "frame" : "pan", id, line: line instanceof SVGElement && !board.slide ? line : null,
		x: event.clientX, y: event.clientY, viewX: board.x, viewY: board.y, moved: false, timer: 0,
		mouse: event.pointerType === "mouse", more: event.shiftKey || event.ctrlKey || event.metaKey, picture: target.classList.contains("idea-image"),
	};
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
	if (gesture.kind === "drag") drag(event, dx, dy);
	else if (gesture.kind === "frame") stretch(event, rect);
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
	else if (done.kind === "frame") $("map-frame-pick").hidden = true;
	else if (!done.moved && event.type !== "pointercancel") tap(event, done);
}

// A press released where it began
function tap(event, done) {
	if (done.line) return selectLink({ from: done.line.dataset.from, index: Number(done.line.dataset.index) });
	if (!done.id) {
		const again = !done.mouse && !board.slide && Date.now() - lastTap.at < DOUBLE_MS && Math.hypot(event.clientX - lastTap.x, event.clientY - lastTap.y) < DOUBLE_PX;
		lastTap = { at: again ? 0 : Date.now(), x: event.clientX, y: event.clientY };
		if (again) addFloating(onSheet(event.clientX, event.clientY));
		else if (!board.slide) select("");
		return;
	}
	if (pressed(done.id)) return;
	if (done.more || mode.kind === "several") return pick(done.id);
	if (done.picture) tapped = idea(done.id).image;
	if (done.id === board.selected && board.picked.size === 1 && !done.mouse && !done.picture) editIdea(done.id, "title");
	else select(done.id);
}

// The rectangle drawn with Shift, which selects the ideas it touches
function stretch(event, rect) {
	const [left, right] = [gesture.x, event.clientX].sort((a, b) => a - b);
	const [top, bottom] = [gesture.y, event.clientY].sort((a, b) => a - b);
	const frame = $("map-frame-pick");
	frame.hidden = false;
	Object.assign(frame.style, { left: `${left - rect.left}px`, top: `${top - rect.top}px`, width: `${right - left}px`, height: `${bottom - top}px` });
	const [x1, y1] = onSheet(left, top);
	const [x2, y2] = onSheet(right, bottom);
	pickAll([...board.places].filter(([, at]) => at.x < x2 && at.x + at.w > x1 && at.y < y2 && at.y + at.h > y1).map(([id]) => id));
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

// The selected ideas go together when the one dragged is among them
function startDrag(press) {
	if (press.id === map.root || press !== gesture) return;
	press.kind = "drag";
	press.ids = board.picked.has(press.id) ? tops() : [press.id];
	press.branch = new Set(press.ids.flatMap(branch));
	for (const id of press.ids) board.nodes.get(id)?.classList.add("dragging");
	navigator.vibrate?.(15);
}

function drag(event, dx, dy) {
	for (const id of gesture.ids) {
		const place = board.places.get(id);
		if (place) board.nodes.get(id).style.transform = `translate(${place.x + dx / board.scale}px, ${place.y + dy / board.scale}px)`;
	}
	gesture.by = [dx / board.scale, dy / board.scale];
	const [mx, my] = onSheet(event.clientX, event.clientY);
	gesture.target = null;
	for (const [id, at] of board.places) {
		if (gesture.branch.has(id) || mx < at.x - 8 || mx > at.x + at.w + 8 || my < at.y - 8 || my > at.y + at.h + 8) continue;
		const share = (my - at.y) / at.h;
		const inside = id === map.root || isFloating(id) || (share > 0.3 && share < 0.7);
		gesture.target = { id, zone: inside ? "child" : share <= 0.3 ? "before" : "after", side: mx < 0 ? "left" : "right" };
	}
	for (const [id, node] of board.nodes) node.dataset.drop = gesture.target?.id === id ? gesture.target.zone : "";
}

function drop({ ids, target, by }) {
	for (const node of board.nodes.values()) {
		node.dataset.drop = "";
		node.classList.remove("dragging");
	}
	if (target) return dropOn(ids, target);
	const floating = by ? ids.filter(isFloating) : [];
	if (!floating.length) return relayout();
	commit(floating.map((id) => ({ op: "edit", id, at: /** @type {[number, number]} */ (idea(id).at.map((each, axis) => Math.round(each + by[axis]))) })));
}

// Puts ideas one after another inside, before or after another
function dropOn(ids, target) {
	const parent = target.zone === "child" ? target.id : idea(target.id).parent;
	const side = target.zone === "child" ? target.side : board.places.get(target.id).side < 0 ? "left" : "right";
	const list = [...siblings(parent)];
	/** @type {import("./model.js").Change[]} */
	const changes = [];
	let after = "";
	for (const id of ids) {
		if (list.includes(id)) list.splice(list.indexOf(id), 1);
		const first = target.zone === "child" ? list.length : list.indexOf(target.id) + (target.zone === "after" ? 1 : 0);
		const index = after ? list.indexOf(after) + 1 : first;
		list.splice(index, 0, id);
		after = id;
		changes.push({ op: "move", id, parent, index });
		if (parent === map.root) changes.push({ op: "edit", id, side, at: null });
		else if (idea(id).at) changes.push({ op: "edit", id, at: null });
	}
	if (target.zone === "child" && idea(parent).collapsed) changes.push({ op: "edit", id: parent, collapsed: false });
	commit(changes);
}

// Lets the selected ideas float where they are, out of their parents, those that already do being left
export function detach() {
	const changes = tops().filter((id) => !isFloating(id) && board.places.has(id)).flatMap((id) => {
		const { x, y, w, h } = board.places.get(id);
		const shift = idea(id).parent === map.root ? 0 : 30;
		/** @type {import("./model.js").Change[]} */
		const made = [{ op: "edit", id, at: [Math.round(x + w / 2), Math.round(y + h / 2 + shift)], color: colorOf(id) }];
		return shift ? /** @type {import("./model.js").Change[]} */ ([{ op: "move", id, parent: map.root }, ...made]) : made;
	});
	commit(changes);
}

// Puts the selected floating ideas back in the layout, as branches of the root
export function attachToRoot() {
	editAll(tops().filter(isFloating), { at: null });
}

