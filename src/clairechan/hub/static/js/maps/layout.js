// @ts-check

import { idea, map, shown } from "./model.js";

// Where each shown idea goes: the root in the middle, its branches on both sides, each idea's children stacked
// and centered on it, a single child on its row. Coordinates are those of the sheet, the root centered on 0, 0

const GAP_X = 40;
const GAP_Y = 8;
const ROOT_GAP_X = 64;
const ROOT_GAP_Y = 22;

/**
 * @param {Map<string, { w: number, h: number }>} sizes
 * @returns {Map<string, { x: number, y: number, w: number, h: number, side: number }>}
 */
export function layout(sizes) {
	const heights = new Map();
	const height = (id) => {
		const children = shown(id);
		const stacked = children.reduce((sum, child) => sum + height(child), 0) + GAP_Y * Math.max(0, children.length - 1);
		heights.set(id, Math.max(sizes.get(id).h, stacked));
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

	const root = sizes.get(map.root);
	places.set(map.root, { x: -root.w / 2, y: -root.h / 2, w: root.w, h: root.h, side: 0 });
	const branches = shown(map.root);
	for (const branch of branches) height(branch);
	const { right, left } = sides(branches, heights);
	for (const [side, ids] of /** @type {[number, string[]][]} */ ([[1, right], [-1, left]])) {
		let top = -(ids.reduce((sum, id) => sum + heights.get(id), 0) + ROOT_GAP_Y * Math.max(0, ids.length - 1)) / 2;
		for (const id of ids) {
			place(id, side * (root.w / 2 + ROOT_GAP_X), top + heights.get(id) / 2, side);
			top += heights.get(id) + ROOT_GAP_Y;
		}
	}
	return places;
}

// The branches the user put on a side stay there; the others, in their order, fill the left side first
// until it holds about half of the height, the rest going right, as MindMeister places them, so a new last branch goes right
function sides(branches, heights) {
	const total = (ids) => ids.reduce((sum, id) => sum + heights.get(id), 0);
	const free = branches.filter((id) => !idea(id).side);
	let best = { right: [], left: [], gap: Infinity };
	for (let cut = 0; cut <= free.length; cut++) {
		const left = branches.filter((id) => idea(id).side === "left" || (!idea(id).side && free.indexOf(id) < cut));
		const right = branches.filter((id) => !left.includes(id));
		const gap = Math.abs(total(right) - total(left));
		if (gap < best.gap) best = { right, left, gap };
	}
	return best;
}

