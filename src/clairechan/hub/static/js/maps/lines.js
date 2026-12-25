// @ts-check

import { $ } from "../dom.js";
import { idea, isFloating, map, shown } from "./model.js";
import { frames } from "./layout.js";
import { board, colorOf, cssColor } from "./view.js";

// What is drawn under the ideas in an SVG: the frames of the boundaries, the lines from each idea to its children,
// and the connections between any two ideas

const SVG = "http://www.w3.org/2000/svg";
const ARROW = 9;

/** @typedef {{ x: number, y: number }} Point */

/** @param {string} tag @param {Record<string, string | number>} attributes @param {string} [className] */
export function shape(tag, attributes, className = "") {
	const node = document.createElementNS(SVG, tag);
	for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, String(value));
	if (className) node.setAttribute("class", className);
	return /** @type {SVGElement} */ (node);
}

export function drawLines() {
	const drawn = [];
	for (const { id, x, y, w, h } of frames(board.places)) {
		const frame = shape("rect", { x, y, width: w, height: h, rx: 14 }, board.slide && !board.slide.has(id) ? "map-frame faded" : "map-frame");
		const { boundary } = idea(id);
		frame.style.stroke = frame.style.fill = cssColor(boundary === "auto" ? colorOf(id) : boundary);
		drawn.push(frame);
	}
	const line = idea(map.root)?.line;
	for (const [id, from] of board.places) {
		for (const child of shown(id).filter((each) => !isFloating(each))) {
			const to = board.places.get(child);
			const path = shape("path", { d: branchLine(line, from, to) }, from.side ? "" : "trunk");
			path.classList.toggle("faded", Boolean(board.slide) && !(board.slide.has(id) && board.slide.has(child)));
			path.style.stroke = cssColor(colorOf(child));
			drawn.push(path);
		}
	}
	for (const { id, links } of map.ideas.values()) links?.forEach((link, index) => drawn.push(...connection(id, link, index)));
	$("links").replaceChildren(...drawn);
}

/** @param {string} line How the map draws its branches @param {import("./layout.js").Place} from @param {import("./layout.js").Place} to */
export function branchLine(line, from, to) {
	const side = to.side;
	const [sx, sy] = [side > 0 ? from.x + from.w : from.x, from.y + from.h / 2];
	const [ex, ey] = [side > 0 ? to.x : to.x + to.w, to.y + to.h / 2];
	if (line === "straight") return `M${sx} ${sy}L${ex} ${ey}`;
	if (from.side && line !== "curved") return elbow(sx, sy, ex, ey, side);
	const reach = from.side ? 20 : 36;
	return `M${sx} ${sy}C${sx + side * reach} ${sy} ${ex - side * reach} ${ey} ${ex} ${ey}`;
}

// A line out of the parent, down its trunk, and into the child with a rounded corner, as MindMeister draws them
function elbow(sx, sy, ex, ey, side) {
	const trunk = sx + side * 16;
	if (Math.abs(ey - sy) < 1) return `M${sx} ${sy}H${ex}`;
	const turn = Math.sign(ey - sy);
	const radius = Math.min(12, Math.abs(ey - sy), Math.abs(ex - trunk));
	return `M${sx} ${sy}H${trunk}V${ey - turn * radius}Q${trunk} ${ey} ${trunk + side * radius} ${ey}H${ex}`;
}

// The shown idea that stands for one hidden in a folded branch
export function visible(id) {
	while (id && !board.places.has(id)) id = idea(id)?.parent;
	return id;
}

/** @param {string} id @param {Protocol.ToClient.Link} link @param {number} index */
function connection(id, link, index) {
	const [start, end] = [visible(id), visible(link.to)];
	if (!start || !end || start === end || (board.slide && !(board.slide.has(start) && board.slide.has(end)))) return [];
	const { from, to, bend, arrive } = curve(board.places.get(start), board.places.get(end));
	const group = shape("g", { "data-from": id, "data-index": index }, "map-link");
	group.classList.toggle("selected", board.link?.from === id && board.link.index === index);
	if (link.color) group.style.setProperty("--c", cssColor(link.color));
	const d = `M${from.x} ${from.y}C${bend.x} ${bend.y} ${arrive.x} ${arrive.y} ${to.x} ${to.y}`;
	// The wide invisible line is what a finger can touch
	group.append(shape("path", { d }, "map-link-touch"), shape("path", { d }, "map-link-line"));
	if (link.arrows !== "none") group.append(arrow(arrive, to));
	if (link.arrows === "both") group.append(arrow(bend, from));
	if (link.label) {
		const [x, y] = [(from.x + 3 * bend.x + 3 * arrive.x + to.x) / 8, (from.y + 3 * bend.y + 3 * arrive.y + to.y) / 8];
		const label = shape("text", { x, y }, "map-link-label");
		label.textContent = link.label;
		group.append(label);
	}
	return [group];
}

// Around what lies between the two ideas: out of their outer sides when one is above the other on the same side of the root,
// else from top to top in an arch
/** @param {import("./layout.js").Place} a @param {import("./layout.js").Place} b */
function curve(a, b) {
	const gap = 4;
	const stacked = a.side && a.side === b.side && a.x < b.x + b.w && b.x < a.x + a.w;
	const end = ({ x, y, w, h }) => (stacked ? { x: a.side > 0 ? x + w + gap : x - gap, y: y + h / 2 } : { x: x + w / 2, y: y - gap });
	const [from, to] = [end(a), end(b)];
	const reach = Math.min(160, 30 + Math.hypot(to.x - from.x, to.y - from.y) * 0.25);
	const pulled = ({ x, y }) => {
		if (stacked) return { x: (a.side > 0 ? Math.max(from.x, to.x) : Math.min(from.x, to.x)) + a.side * reach, y };
		return { x: x + (from.x + to.x - 2 * x) * 0.1, y: Math.min(from.y, to.y) - reach };
	};
	return { from, to, bend: pulled(from), arrive: pulled(to) };
}

/** @param {Point} from @param {Point} tip */
function arrow(from, tip) {
	const angle = Math.atan2(tip.y - from.y, tip.x - from.x);
	const wing = (turn) => `${tip.x - ARROW * Math.cos(angle + turn)} ${tip.y - ARROW * Math.sin(angle + turn)}`;
	return shape("path", { d: `M${wing(0.45)}L${tip.x} ${tip.y}L${wing(-0.45)}` }, "map-link-arrow");
}

