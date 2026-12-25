// @ts-check

import { map, reader } from "./model.js";

// Where each shown idea goes: the root in the middle, its branches on both sides, each idea's children stacked
// and centered on it, a single child on its row, and the floating ideas where the user put them.
// Coordinates are those of the sheet, the root centered on 0, 0

/** @typedef {{ x: number, y: number, w: number, h: number, side: number }} Place */

const GAP_X = 40;
const GAP_Y = 8;
const ROOT_GAP_X = 64;
const ROOT_GAP_Y = 22;
// What a boundary leaves around the branch it frames
const FRAME = 9;

/**
 * @param {Map<string, { w: number, h: number }>} sizes
 * @param {import("./model.js").Tree} [tree]
 * @returns {Map<string, Place>}
 */
export function layout(sizes, tree = map) {
	const { idea, shown, isFloating } = reader(tree);
	const heights = new Map();
	const height = (id) => {
		const children = shown(id);
		const stacked = children.reduce((sum, child) => sum + height(child), 0) + GAP_Y * Math.max(0, children.length - 1);
		heights.set(id, Math.max(sizes.get(id).h, stacked) + (idea(id).boundary ? 2 * FRAME : 0));
		return heights.get(id);
	};
	const places = new Map();
	const place = (id, x, middle, side) => {
		const { w, h } = sizes.get(id);
		places.set(id, { x: side > 0 ? x : x - w, y: middle - h / 2, w, h, side });
		const children = shown(id);
		let top = middle - (children.reduce((sum, child) => sum + heights.get(child), 0) + GAP_Y * Math.max(0, children.length - 1)) / 2;
		for (const child of children) {
			place(child, x + side * (w + GAP_X), top + heights.get(child) / 2, side);
			top += heights.get(child) + GAP_Y;
		}
	};

	const root = sizes.get(tree.root);
	places.set(tree.root, { x: -root.w / 2, y: -root.h / 2, w: root.w, h: root.h, side: 0 });
	for (const branch of shown(tree.root)) height(branch);
	const { right, left } = sides(shown(tree.root).filter((id) => !isFloating(id)).map(idea), heights);
	for (const [side, ids] of /** @type {[number, string[]][]} */ ([[1, right], [-1, left]])) {
		let top = -(ids.reduce((sum, id) => sum + heights.get(id), 0) + ROOT_GAP_Y * Math.max(0, ids.length - 1)) / 2;
		for (const id of ids) {
			place(id, side * (root.w / 2 + ROOT_GAP_X), top + heights.get(id) / 2, side);
			top += heights.get(id) + ROOT_GAP_Y;
		}
	}
	for (const id of shown(tree.root).filter(isFloating)) {
		const [x, y] = idea(id).at;
		const side = x < 0 ? -1 : 1;
		place(id, x - (side * sizes.get(id).w) / 2, y, side);
	}
	return places;
}

// The frame around each branch that has a boundary, the outer ones first
/** @param {Map<string, Place>} places @param {import("./model.js").Tree} [tree] */
export function frames(places, tree = map) {
	const { idea, shown, isFloating } = reader(tree);
	/** @type {{ id: string, x: number, y: number, w: number, h: number }[]} */
	const found = [];
	const extent = (id) => {
		const own = places.get(id);
		let [left, top, right, bottom] = [own.x, own.y, own.x + own.w, own.y + own.h];
		const index = found.length;
		for (const child of shown(id).filter((each) => !isFloating(each))) {
			const inside = extent(child);
			[left, top, right, bottom] = [Math.min(left, inside[0]), Math.min(top, inside[1]), Math.max(right, inside[2]), Math.max(bottom, inside[3])];
		}
		if (!idea(id).boundary) return [left, top, right, bottom];
		[left, top, right, bottom] = [left - FRAME, top - FRAME, right + FRAME, bottom + FRAME];
		found.splice(index, 0, { id, x: left, y: top, w: right - left, h: bottom - top });
		return [left, top, right, bottom];
	};
	if (tree.root) for (const id of [tree.root, ...shown(tree.root).filter(isFloating)]) extent(id);
	return found;
}

// The branches the user put on a side stay there; the others, in their order, fill the left side first
// until it holds about half of the height, the rest going right, as MindMeister places them, so a new last branch goes right
/** @param {import("./model.js").Idea[]} branches @param {Map<string, number>} heights */
function sides(branches, heights) {
	const total = (ids) => ids.reduce((sum, id) => sum + heights.get(id), 0);
	const free = branches.filter(({ side }) => !side);
	let best = { right: [], left: [], gap: Infinity };
	for (let cut = 0; cut <= free.length; cut++) {
		const left = branches.filter((each) => each.side === "left" || (!each.side && free.indexOf(each) < cut)).map(({ id }) => id);
		const right = branches.map(({ id }) => id).filter((id) => !left.includes(id));
		const gap = Math.abs(total(right) - total(left));
		if (gap < best.gap) best = { right, left, gap };
	}
	return best;
}

