// @ts-check

// A sheet moved and scaled as a whole inside the surface that shows it, as a mind map and the live view are.
// What the code asks glides there, what a finger or the mouse holds follows at once

const MIN_SCALE = 0.15;
const MAX_SCALE = 3;
// How fast the sheet glides to where a zoom sends it: it covers 63% of the way in this time, 95% in three times it
const GLIDE_MS = 70;

/** @typedef {{ x: number, y: number, scale: number }} View */
/** @typedef {View & { aim: View }} Sheet What the screen shows, and where it glides to */
/** @typedef {{ x: number, y: number }} Point */

/**
 * The moves of a sheet its owner keeps and reads
 * @param {Sheet} sheet
 * @param {() => HTMLElement} surface The element the sheet moves in
 * @param {() => void} draw Shows the sheet where it is, at each frame of a glide
 */
export function viewport(sheet, surface, draw) {
	let frame = 0;
	let lastFrame = 0;

	// x, y and the scale each cover the same share of their way per frame, which keeps the point a zoom was aimed at
	// still on the screen all along
	function step(now) {
		const share = 1 - Math.exp(-(lastFrame ? now - lastFrame : 16) / GLIDE_MS);
		const { aim } = sheet;
		const arrived = Math.abs(aim.scale - sheet.scale) < 0.001 && Math.abs(aim.x - sheet.x) < 0.5 && Math.abs(aim.y - sheet.y) < 0.5;
		for (const key of /** @type {const} */ (["x", "y", "scale"])) sheet[key] = arrived ? aim[key] : sheet[key] + (aim[key] - sheet[key]) * share;
		draw();
		lastFrame = arrived ? 0 : now;
		frame = arrived ? 0 : requestAnimationFrame(step);
	}

	/** @param {View} aim */
	function glide(aim) {
		sheet.aim = aim;
		frame ||= requestAnimationFrame(step);
	}

	return {
		glide,

		/**
		 * Puts the sheet at once where a finger or the mouse holds it, stopping a glide
		 * @param {View} view
		 */
		hold(view = sheet) {
			cancelAnimationFrame(frame);
			frame = lastFrame = 0;
			sheet.aim = { x: view.x, y: view.y, scale: view.scale };
			Object.assign(sheet, sheet.aim);
			draw();
		},

		/** @param {number} factor */
		zoom(factor, cx = surface().clientWidth / 2, cy = surface().clientHeight / 2) {
			glide(scaled(sheet.aim, factor, cx, cy));
		},

		/**
		 * Shows boxes of the sheet as large as the surface holds them all, up to `largest` times their size,
		 * clear of the bands that controls cover along its top and its bottom
		 * @param {{ x: number, y: number, w: number, h: number }[]} boxes
		 */
		show(boxes, largest = 1, covered = { top: 0, bottom: 0 }) {
			const [left, top] = [Math.min(...boxes.map((box) => box.x)), Math.min(...boxes.map((box) => box.y))];
			const [right, bottom] = [Math.max(...boxes.map((box) => box.x + box.w)), Math.max(...boxes.map((box) => box.y + box.h))];
			const { width, height } = surface().getBoundingClientRect();
			const room = height - covered.top - covered.bottom;
			const scale = Math.min(largest, Math.max(MIN_SCALE, Math.min(width / (right - left + 60), room / (bottom - top + 60))));
			glide({ x: width / 2 - ((left + right) / 2) * scale, y: covered.top + room / 2 - ((top + bottom) / 2) * scale, scale });
		},

		/**
		 * Brings a box of the sheet that went out of the surface back in it, moving the sheet as little as it takes
		 * @param {{ x: number, y: number, w: number, h: number }} box
		 */
		reveal(box) {
			const { width, height } = surface().getBoundingClientRect();
			const margin = 40;
			const { x, y, scale } = sheet.aim;
			const [left, top] = [box.x * scale + x, box.y * scale + y];
			const [right, bottom] = [left + box.w * scale, top + box.h * scale];
			const [dx, dy] = [Math.max(0, margin - left) - Math.max(0, right - width + margin), Math.max(0, margin - top) - Math.max(0, bottom - height + margin)];
			if (dx || dy) glide({ x: x + dx, y: y + dy, scale });
		},

		/**
		 * A point of the screen on the sheet
		 * @param {number} clientX
		 * @param {number} clientY
		 */
		onSheet(clientX, clientY) {
			const { left, top } = surface().getBoundingClientRect();
			return [(clientX - left - sheet.x) / sheet.scale, (clientY - top - sheet.y) / sheet.scale];
		},
	};
}

/**
 * The view scaled by `factor` around a point of the surface, which stays where it is on the screen
 * @param {View} view
 * @param {number} factor
 * @param {number} cx
 * @param {number} cy
 * @returns {View}
 */
export function scaled(view, factor, cx, cy) {
	const scale = Math.min(MAX_SCALE, Math.max(MIN_SCALE, view.scale * factor));
	return { x: cx - (cx - view.x) * (scale / view.scale), y: cy - (cy - view.y) * (scale / view.scale), scale };
}

/**
 * The view two fingers leave once at `a` and `b`, which were `apart` pixels from one another
 * @param {View} view
 * @param {Point} a
 * @param {Point} b
 * @param {number} apart
 * @param {DOMRect} rect Where the surface is on the screen
 */
export function pinched(view, a, b, apart, rect) {
	return scaled(view, Math.hypot(a.x - b.x, a.y - b.y) / apart, (a.x + b.x) / 2 - rect.left, (a.y + b.y) / 2 - rect.top);
}

/**
 * The wheel zooms toward the pointer, a pinch of a trackpad too (Ctrl); a trackpad's two fingers scrolling sideways,
 * or Shift with the wheel, move the sheet
 * @param {HTMLElement} surface
 * @param {Sheet} sheet
 * @param {ReturnType<typeof viewport>} port
 */
export function wireWheel(surface, sheet, port) {
	surface.addEventListener("wheel", (event) => {
		event.preventDefault();
		if (event.deltaX && !event.ctrlKey) return port.hold({ x: sheet.aim.x - event.deltaX, y: sheet.aim.y - event.deltaY, scale: sheet.aim.scale });
		const rect = surface.getBoundingClientRect();
		const pixels = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? event.deltaY * 40 : event.deltaY;
		port.zoom(Math.exp(-pixels / 400), event.clientX - rect.left, event.clientY - rect.top);
	}, { passive: false });
}
