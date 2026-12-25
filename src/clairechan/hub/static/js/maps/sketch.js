// @ts-check

import { element } from "../dom.js";
import { inline } from "../markdown.js";
import { reader, treeOf } from "./model.js";
import { frames, layout } from "./layout.js";
import { branchLine, shape } from "./lines.js";
import { colorOf, cssColor, ink, shapeOf } from "./view.js";

// A map drawn small in an SVG, laid out as on its board from the widths a canvas measures.
// Its title and its branches stay readable in any room, while the text under them turns into bars once too small to read

// The font size and the longest line of each level on the board, then the smallest size it is drawn at, in pixels of the screen,
// and the share of the room its longest line takes when drawn larger than on the board
const LEVELS = [
	{ size: 20, width: 280, least: 12, share: 0.24 },
	{ size: 14, width: 216, least: 10, share: 0.18 },
	{ size: 14, width: 232, least: 0, share: 0 },
];
const LINE_HEIGHT = 1.35;
// What each shape leaves around its text on the board, sideways then above and under it, and how round it is
const BOXES = { root: [20, 10, 12], pill: [12, 5, 16], rounded: [10, 5, 8], rect: [10, 5, 2], line: [4, 3, 0], plain: [4, 3, 0] };
// The size of a picture, which only its file tells
const PICTURE = { w: 160, h: 100 };
const READABLE_PX = 7.5;
// The length of a bar next to that of its text
const SHORTEST_BAR = 0.5;
const LONGEST_BAR = 2;
const MARGIN_PX = 14;

/** @typedef {{ size: number, lines: string[], padX: number, padY: number, round: number, w: number, h: number }} Block */

const canvas = element("canvas").getContext("2d");

/**
 * @param {HTMLElement} box Its content gives way to the map, drawn as large as it holds
 * @param {import("./model.js").Idea[]} ideas
 */
export function drawSketch(box, ideas) {
	const tree = treeOf(ideas);
	const { idea, shown, depth, isFloating } = reader(tree);
	const { theme, font, line } = idea(tree.root);
	Object.assign(box.dataset, { theme, font });
	const room = { w: box.clientWidth - 2 * MARGIN_PX, h: box.clientHeight - 2 * MARGIN_PX };
	const { measure, width } = measurer(box, tree, room.w);
	const { blocks, places, bounds, scale, bars, bar } = fitted(tree, room, measure);

	const [w, h] = [box.clientWidth / scale, box.clientHeight / scale];
	const svg = shape("svg", { viewBox: `${bounds.x + (bounds.w - w) / 2} ${bounds.y + (bounds.h - h) / 2} ${w} ${h}`, "aria-hidden": "true" });
	for (const { id, x, y, w, h } of frames(places, tree)) {
		const frame = shape("rect", { x, y, width: w, height: h, rx: 14 }, "map-frame");
		const { boundary } = idea(id);
		frame.style.stroke = frame.style.fill = cssColor(boundary === "auto" ? colorOf(id, tree) : boundary);
		svg.append(frame);
	}

	// One path per color and width holds all its lines, as a map may have hundreds
	const strokes = new Map();
	const stroke = (/** @type {string} */ color, /** @type {number} */ thickness, /** @type {string} */ d) => {
		const key = `${color} ${thickness}`;
		if (!strokes.has(key)) strokes.set(key, { color, thickness, d: "" });
		strokes.get(key).d += d;
	};
	const [thin, thick] = [Math.max(2, 0.9 / scale), Math.max(3.5, 1.5 / scale)];
	for (const [id, from] of places) {
		for (const child of shown(id).filter((each) => !isFloating(each))) stroke(cssColor(colorOf(child, tree)), from.side ? thin : thick, branchLine(line, from, places.get(child)));
	}

	const over = [];
	for (const [id, { x, y, w, h, side }] of places) {
		const { size, lines, padX, padY, round } = blocks.get(id);
		const form = shapeOf(id, tree);
		const color = colorOf(id, tree);
		const filled = form !== "plain" && form !== "line";
		if (form === "line") stroke(cssColor(color), thin, `M${x} ${y + h}h${w}`);
		if (filled) {
			const back = shape("rect", { x, y, width: w, height: h, rx: round });
			back.style.fill = depth(id) ? cssColor(color) : "var(--map-root)";
			over.push(back);
		}
		const { collapsed, image } = idea(id);
		if (image) over.push(shape("rect", { x: x + padX, y: y + padY, width: PICTURE.w, height: PICTURE.h, rx: 6 }, "map-sketch-picture"));
		if (collapsed && depth(id)) {
			const fold = shape("circle", { cx: side < 0 ? x - 16 : x + w + 16, cy: y + h / 2, r: Math.max(7, 2 / scale) });
			fold.style.fill = cssColor(color);
			over.push(fold);
		}
		lines.forEach((text, index) => {
			const middle = y + h - padY - (lines.length - index - 0.5) * size * LINE_HEIGHT;
			if (bars && depth(id) > 1) {
				if (!filled) stroke("bar", Math.max(5, 0.9 / scale), `M${x + padX} ${middle}h${width(id, text) * bar}`);
				return;
			}
			const words = shape("text", { x: x + padX, y: middle, "font-size": size }, depth(id) ? "" : "map-sketch-title");
			if (filled) words.style.fill = depth(id) ? ink(color) : "var(--map-root-ink)";
			words.textContent = text;
			over.push(words);
		});
	}
	for (const { color, thickness, d } of strokes.values()) {
		const path = shape("path", { d, "stroke-width": thickness }, color === "bar" ? "map-sketch-bars" : "");
		if (color !== "bar") path.style.stroke = color;
		svg.append(path);
	}
	svg.append(...over);
	box.replaceChildren(svg);
}

/**
 * Where each visible idea goes for the map to fill a room, and at which scale. `bars` tells whether the texts turned into bars
 * @param {import("./model.js").Tree} tree
 * @param {{ w: number, h: number }} room In pixels of the screen
 * @param {(id: string, scale: number, bar: number) => Block} measure
 */
function fitted(tree, room, measure) {
	const { idea, shown } = reader(tree);
	const visible = [tree.root];
	for (let index = 0; index < visible.length; index++) visible.push(...shown(visible[index]));
	/** @param {number} scale @param {number} bar How long a bar is next to its text, 1 when the texts are written */
	const laidOut = (scale, bar) => {
		const blocks = new Map(visible.map((id) => [id, measure(id, scale, bar)]));
		const places = layout(blocks, tree);
		const bounds = around([...places.values(), ...frames(places, tree)]);
		return { blocks, places, bounds, fitting: Math.min(1, room.w / bounds.w, room.h / bounds.h) };
	};
	const board = laidOut(1, 1);
	// The branches stay on the side the board gives them
	for (const id of shown(tree.root)) idea(id).side ||= board.places.get(id).side < 0 ? "left" : "right";
	const largest = READABLE_PX / LEVELS[2].size;
	const bars = board.fitting < largest;
	let bar = bars ? SHORTEST_BAR : 1;

	// The smaller the map is drawn, the larger its title and its branches are on it, which makes it smaller again until it settles
	let scale = bars ? largest : board.fitting;
	let drawing = laidOut(scale, bar);
	for (let turn = 0; turn < 8 && drawing.fitting < scale * 0.98; turn++) {
		scale = drawing.fitting;
		drawing = laidOut(scale, bar);
	}
	// A map as high as the room lengthens its bars into the width it leaves
	for (let turn = 0; bars && turn < 3; turn++) {
		bar = Math.min(LONGEST_BAR, Math.max(SHORTEST_BAR, (bar * room.w) / (drawing.bounds.w * scale)));
		drawing = laidOut(scale, bar);
	}
	return { ...drawing, scale: Math.min(scale, drawing.fitting), bars, bar };
}

/** @param {{ x: number, y: number, w: number, h: number }[]} boxes */
function around(boxes) {
	const [x, y] = [Math.min(...boxes.map((box) => box.x)), Math.min(...boxes.map((box) => box.y))];
	return { x, y, w: Math.max(...boxes.map((box) => box.x + box.w)) - x, h: Math.max(...boxes.map((box) => box.y + box.h)) - y };
}

/**
 * What measures the ideas of a tree at the scale it is drawn at, and a text as an idea shows it
 * @param {HTMLElement} box
 * @param {import("./model.js").Tree} tree
 * @param {number} room The width of the drawing, in pixels of the screen
 */
function measurer(box, tree, room) {
	const { idea, depth, shown } = reader(tree);
	const style = getComputedStyle(box);
	const fonts = [`700 100px ${style.getPropertyValue("--map-font") || style.getPropertyValue("--display")}`, `100px ${style.fontFamily}`];
	const most = shown(tree.root).length > 12 ? 1 : 2;
	const known = new Map();
	const titles = new Map();
	const width = (/** @type {string} */ id, /** @type {string} */ text, size = LEVELS[Math.min(depth(id), 2)].size) => {
		const font = fonts[Math.min(depth(id), 1)];
		const key = font + text;
		if (!known.has(key)) {
			canvas.font = font;
			known.set(key, canvas.measureText(text).width / 100);
		}
		return known.get(key) * size;
	};

	/** @param {string} id @param {number} scale @param {number} bar @returns {Block} */
	const measure = (id, scale, bar) => {
		const { title, icons, image, width: own } = idea(id);
		if (!titles.has(id)) titles.set(id, `${icons ? `${icons} ` : ""}${title.split("\n").map((line) => inline(element("span"), line).textContent).join("\n")}`);
		const level = LEVELS[Math.min(depth(id), 2)];
		const size = Math.max(level.size, (level.least * Math.min(1.4, Math.max(1, room / 500))) / scale);
		const larger = size / level.size;
		const [padX, padY, round] = BOXES[shapeOf(id, tree)].map((each) => each * larger);
		const longest = larger > 1 ? (level.share * room) / scale : own ? own - 2 * padX : level.width;
		const lines = wrapped(titles.get(id), longest, (text) => width(id, text, size), larger > 1 ? most : Infinity);
		const text = Math.max(...lines.map((line) => width(id, line, size))) * (depth(id) > 1 ? bar : 1);
		const w = Math.max(text, image ? PICTURE.w : 0) + 2 * padX;
		return { size, lines, padX, padY, round, w, h: lines.length * size * LINE_HEIGHT + 2 * padY + (image ? PICTURE.h + 4 : 0) };
	};
	return { measure, width };
}

/**
 * A text on lines of a width, at `most` that many, what does not fit cut with three dots
 * @param {string} text
 * @param {number} longest
 * @param {(text: string) => number} width
 * @param {number} most
 */
function wrapped(text, longest, width, most) {
	const lines = [];
	for (const source of text.split("\n")) {
		let line = "";
		for (const word of source.split(" ")) {
			const longer = line ? `${line} ${word}` : word;
			if (line && width(longer) > longest) {
				lines.push(line);
				line = word;
			} else line = longer;
		}
		lines.push(line);
	}
	const kept = lines.slice(0, most);
	if (lines.length > most) kept[most - 1] += "...";
	return kept.map((line) => {
		let cut = line;
		while (cut.length > 4 && width(cut) > longest) cut = `${cut.replace(/\.{3}$/, "").slice(0, -1).trimEnd()}...`;
		return cut;
	});
}

