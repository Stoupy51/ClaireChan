// What the acts of the film share: building the stage, timing, light, and Claire as one actor that moves and changes pose
import { animate, words } from "./motion.js";
import { canvas, floor, H, halftone, random, W } from "./space.js";

export const GOLD = [255, 150, 60];
export const EVENING = [255, 175, 80];
export const NIGHT_BLUE = [70, 110, 255];
export const NEON = [190, 80, 255];

export const add = (parent, markup) => {
	parent.insertAdjacentHTML("beforeend", markup);
	return parent.lastElementChild;
};

export const loaded = (source) => new Promise((resolve, reject) => {
	const image = new Image();
	image.onload = () => resolve(image);
	image.onerror = () => reject(new Error(`${source} is missing`));
	image.src = source;
});

// Timing: every act sets the whole of its stage from the second it is sought to
export const clamp = (value) => Math.min(1, Math.max(0, value));
export const span = (second, from, to) => clamp((second - from) / (to - from));
export const easeInOut = (x) => (x < 0.5 ? 4 * x ** 3 : 1 - (-2 * x + 2) ** 3 / 2);
export const easeOut = (x) => 1 - (1 - x) ** 3;
export const lerp = (from, to, share) => from + (to - from) * share;
export const mix = ([x, y], [toX, toY], share) => [lerp(x, toX, share), lerp(y, toY, share)];
// A point on the way from `from` to `to`, bowed upwards by `lift` pixels
export const arc = (from, to, share, lift = 140) => {
	const middle = [(from[0] + to[0]) / 2, Math.min(from[1], to[1]) - lift];
	return mix(mix(from, middle, share), mix(middle, to, share), share);
};

export function show(element, opacity) {
	element.style.opacity = String(opacity);
	element.style.visibility = opacity > 0 ? "visible" : "hidden";
}

export function glow(context, [x, y], radius, alpha, color = "255,222,140") {
	if (alpha <= 0 || radius <= 0) return;
	const light = context.createRadialGradient(x, y, 0, x, y, radius);
	light.addColorStop(0, `rgba(${color},${alpha})`);
	light.addColorStop(1, `rgba(${color},0)`);
	context.fillStyle = light;
	context.fillRect(x - radius, y - radius, 2 * radius, 2 * radius);
}

// The fading tail behind what `at` places at each second
export function tail(context, at, second, alpha, color = "255,222,140") {
	if (alpha <= 0) return;
	context.lineCap = "round";
	let head = at(second);
	for (let step = 1; step <= 24; step++) {
		const point = at(second - step * 0.014);
		context.strokeStyle = `rgba(${color},${alpha * (1 - step / 25) ** 2})`;
		context.lineWidth = 9 * (1 - step / 30);
		context.beginPath();
		context.moveTo(...head);
		context.lineTo(...point);
		context.stroke();
		head = point;
	}
}

// Golden motes rising around a point between two seconds, the sign that something starts
export function motes(context, second, [x, y], { from, to, count = 60, seed = 31, spread = 620 }) {
	const next = random(seed);
	for (let index = 0; index < count; index++) {
		const [born, aside, speed, size] = [from + next() * (to - from), (next() - 0.5) * spread, 60 + next() * 90, 2 + next() * 4];
		const age = second - born;
		if (age > 0 && age < 2.4) {
			const sway = Math.sin(age * 2 + index) * 18;
			glow(context, [x + aside + sway, y - speed * age - age * 20], size * 3, Math.sin((Math.PI * age) / 2.4) * 0.8);
		}
	}
}

// Specks that leave `from` and gather at `to`, one thing turning into another
export function stream(context, second, at, sources, to, { duration = 1.0, color = "255,222,140", seed = 3 } = {}) {
	const next = random(seed);
	for (const source of sources) {
		const [delay, lift, size] = [next() * 0.45, 40 + next() * 220, 2 + next() * 3.5];
		const share = easeInOut(span(second, at + delay, at + delay + duration));
		if (share <= 0 || share >= 1) continue;
		const point = arc(source, typeof to === "function" ? to(next) : to, share, lift);
		glow(context, point, size * 3.2, 0.9 * Math.min(1, (1 - share) * 4), color);
	}
}

// The pictures of her skin stacked in one box, placed by where her image's middle is, its height and how far it sits below the frame
export function actor(stage, poses, style = "") {
	const box = add(stage, `<div class="actor" style="${style}">${poses.map((pose) => `<img class="cutout" src="/skin/${pose}.png">`).join("")}</div>`);
	const pictures = Object.fromEntries(poses.map((pose, index) => [pose, box.children[index]]));
	return {
		box,
		// `faces` gives each pose its share of the picture, so that a change of pose is a crossfade
		place(x, height, faces, { drop = 0, opacity = 1 } = {}) {
			Object.assign(box.style, { height: `${height}px`, left: `${x - (height * 850) / 608 / 2}px`, bottom: `${-8 - drop}px` });
			const total = Object.values(faces).reduce((sum, share) => sum + share, 0);
			for (const [pose, picture] of Object.entries(pictures)) picture.style.opacity = String((faces[pose] ?? 0) / total);
			show(box, opacity);
		},
	};
}

// Her face, for an image of the height given whose middle is at `x`
export const head = (x, height, drop = 0) => [x, 1088 + drop - height * 0.55];

export function canvasLayer(stage, z) {
	const context = canvas(stage);
	if (z !== undefined) context.canvas.style.zIndex = String(z);
	return context;
}

// The floor and the sky; paint draws what stands on the horizon first
export function ground(stage, { paint, ...options }) {
	const context = canvas(stage);
	paint?.(context);
	floor(context, options);
	return [context.canvas, add(stage, `<div class="layer vignette"></div>`)];
}

export const eveningFloor = (stage) => ground(stage, { glow: EVENING, horizon: 720, glyphs: "no em-dash in docs commit in English tabs ", lightX: -3, lightZ: 5, spread: 6 });

export async function roomPicture(context) {
	halftone(context, await loaded("generated/room-22.png"), { cell: 8, gain: 1.15 });
	const shade = context.createLinearGradient(0, 0, 0, H);
	shade.addColorStop(0, "rgba(0,0,0,0.15)");
	shade.addColorStop(0.75, "rgba(0,0,0,0.35)");
	shade.addColorStop(1, "rgba(0,0,0,0.85)");
	context.fillStyle = shade;
	context.fillRect(0, 0, W, H);
}

export function title(stage, markup, style, at = 0.1) {
	const element = add(stage, `<h1 class="title" style="${style}">${markup}</h1>`);
	words(element, at);
	return element;
}

export function caption(stage, text, at, style = "") {
	const element = add(stage, `<div class="caption" style="${style}">${text}</div>`);
	// Its pill comes with its first word, or an empty one shows until then
	animate(element, [{ opacity: 0 }, { opacity: 1 }], at, 0.3);
	words(element, at, { stagger: 0.06 });
	return element;
}

// Fades out, and a little up, what an act is done with: only from `at` on, so that it leaves the entrance alone
export const leave = (element, at, duration = 0.4) =>
	element.animate([{ opacity: 0, translate: "0 -30px" }], { delay: at * 1000, duration: duration * 1000, easing: "ease-in", fill: "forwards" }).persist();

