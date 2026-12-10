// The space the night look stands things in, painted on canvases: a glossy floor of glowing dots or letters, LED-matrix pictures and stars
export const W = 1920;
export const H = 1080;

export function random(seed) {
	let state = seed >>> 0;
	return () => {
		state = (state + 0x6d2b79f5) >>> 0;
		let mixed = Math.imul(state ^ (state >>> 15), 1 | state);
		mixed ^= mixed + Math.imul(mixed ^ (mixed >>> 7), 61 | mixed);
		return ((mixed ^ (mixed >>> 14)) >>> 0) / 4294967296;
	};
}

export function canvas(parent, className = "layer") {
	const element = document.createElement("canvas");
	element.width = W;
	element.height = H;
	element.className = className;
	parent.append(element);
	return element.getContext("2d");
}

// A floor seen from a camera at height 1, lit by a pool of light at (lightX, lightZ); glyphs replace the dots by letters of a text
export function floor(context, { horizon = 640, glow = [255, 170, 80], lightX = 0, lightZ = 6, spread = 5, glyphs = "", seed = 1, density = 1 }) {
	const next = random(seed);
	const focal = 1100;
	const sky = context.createLinearGradient(0, 0, 0, horizon);
	sky.addColorStop(0, "rgba(0,0,0,0)");
	sky.addColorStop(1, `rgba(${glow},0.22)`);
	context.fillStyle = sky;
	context.fillRect(0, 0, W, horizon);
	const ground = context.createLinearGradient(0, horizon, 0, H);
	ground.addColorStop(0, `rgba(${glow},0.16)`);
	ground.addColorStop(1, "rgba(0,0,0,0)");
	context.fillStyle = ground;
	context.fillRect(0, horizon, W, H - horizon);
	const step = 0.16 / density;
	for (let z = 60; z > 1.15; z -= step * z * 0.35) {
		const y = horizon + focal / z;
		if (y > H + 10) continue;
		const size = Math.max(0.6, 34 / z);
		const pitch = step * z * 0.35 * (glyphs ? 1.6 : 1);
		// A random phase per row, or the dots of every row line up into vertical streaks
		for (let x = -z * 1.1 - next() * pitch; x < z * 1.1; x += pitch * (0.7 + next() * 0.6)) {
			const screenX = W / 2 + (focal * x) / z;
			if (screenX < -20 || screenX > W + 20) continue;
			const pool = Math.exp(-(((x - lightX) ** 2) + ((z - lightZ) ** 2) * 0.35) / spread);
			const light = Math.min(1, 0.08 + pool * 1.1 + (next() < 0.04 ? 0.5 : 0)) * (0.55 + next() * 0.45);
			const fade = Math.min(1, (y - horizon) / 40);
			context.fillStyle = `rgba(${glow.map((channel) => Math.min(255, channel + light * 90))},${light * fade})`;
			if (glyphs) {
				context.font = `600 ${size * 1.3}px "Cascadia Mono", monospace`;
				context.fillText(glyphs[Math.floor(next() * glyphs.length)], screenX, y);
			} else {
				context.beginPath();
				context.arc(screenX, y, size * 0.32, 0, Math.PI * 2);
				context.fill();
			}
		}
	}
}

// A picture redrawn as an LED matrix: one dot per cell, its size from the brightness, its colour from the picture
export function halftone(context, image, { x = 0, y = 0, width = W, height = H, cell = 9, gain = 1.25, floorLevel = 0.06 }) {
	const columns = Math.ceil(width / cell);
	const rows = Math.ceil(height / cell);
	const sample = document.createElement("canvas");
	sample.width = columns;
	sample.height = rows;
	const sampling = sample.getContext("2d");
	sampling.drawImage(image, 0, 0, columns, rows);
	const pixels = sampling.getImageData(0, 0, columns, rows).data;
	for (let row = 0; row < rows; row++) {
		for (let column = 0; column < columns; column++) {
			const index = (row * columns + column) * 4;
			const [red, green, blue] = [pixels[index], pixels[index + 1], pixels[index + 2]];
			const brightness = (0.2126 * red + 0.7152 * green + 0.0722 * blue) / 255;
			const radius = (cell / 2) * Math.min(1, floorLevel + brightness ** 0.9 * gain);
			context.fillStyle = `rgb(${Math.min(255, red * gain)},${Math.min(255, green * gain)},${Math.min(255, blue * gain)})`;
			context.beginPath();
			context.arc(x + column * cell + cell / 2, y + row * cell + cell / 2, radius, 0, Math.PI * 2);
			context.fill();
		}
	}
}

// Buildings of lit windows, the neon city of gain 2
export function city(context, { horizon = 640, seed = 7, hues = ["#ff5fd2", "#6f8bff", "#ffcf4d", "#58f0ff"] }) {
	const next = random(seed);
	for (let layer = 0; layer < 3; layer++) {
		const scale = 0.55 + layer * 0.3;
		for (let left = -80; left < W; left += (140 + next() * 160) * scale) {
			const width = (110 + next() * 150) * scale;
			const top = horizon - (180 + next() * 380) * scale;
			context.fillStyle = `rgba(14,10,30,${0.7 + layer * 0.1})`;
			context.fillRect(left, top, width, horizon - top);
			const hue = hues[Math.floor(next() * hues.length)];
			const pitch = 14 * scale;
			for (let row = top + 12 * scale; row < horizon - 10; row += pitch * 1.8) {
				for (let column = left + 10 * scale; column < left + width - 10 * scale; column += pitch) {
					if (next() < 0.42) continue;
					context.globalAlpha = (0.35 + next() * 0.65) * (0.5 + layer * 0.25);
					context.fillStyle = hue;
					context.fillRect(column, row, pitch * 0.45, pitch * 1.2);
				}
			}
			context.globalAlpha = 1;
		}
	}
}

// Specks blowing off the right edge of a box, the origin video's words dissolving into particles
export function sparks(context, { left, top, width, height, color = "255,210,63", count = 420, seed = 9 }) {
	const next = random(seed);
	for (let index = 0; index < count; index++) {
		const reach = next() ** 2.2;
		const size = 1.5 + next() * 5 * (1 - reach);
		context.fillStyle = `rgba(${color},${(1 - reach) * (0.4 + next() * 0.6)})`;
		context.fillRect(left + width * 0.82 + reach * width * 0.9, top + next() * height - reach * height * 0.4, size, size);
	}
}

export function stars(context, { count = 220, seed = 3, top = 0, bottom = 640, color = "255,255,255" }) {
	const next = random(seed);
	for (let index = 0; index < count; index++) {
		const size = next() ** 3 * 2.6 + 0.4;
		context.fillStyle = `rgba(${color},${0.3 + next() * 0.7})`;
		context.shadowColor = `rgba(${color},0.9)`;
		context.shadowBlur = size * 4;
		context.beginPath();
		context.arc(next() * W, top + next() * (bottom - top), size, 0, Math.PI * 2);
		context.fill();
	}
	context.shadowBlur = 0;
}

// Big numbers or words in red LED dots, like the origin video's heartbeat counter
export function led(context, text, { x, y, size = 260, color = "255,50,50", font = "Anton", pitch = 9 }) {
	const sample = document.createElement("canvas");
	sample.width = Math.ceil(size * text.length * 0.7);
	sample.height = Math.ceil(size * 1.2);
	const sampling = sample.getContext("2d");
	sampling.fillStyle = "#fff";
	sampling.font = `${size}px ${font}`;
	sampling.textBaseline = "top";
	sampling.fillText(text, 0, size * 0.08);
	const pixels = sampling.getImageData(0, 0, sample.width, sample.height).data;
	for (let row = 0; row < sample.height; row += pitch) {
		for (let column = 0; column < sample.width; column += pitch) {
			const on = pixels[(row * sample.width + column) * 4 + 3] > 128;
			context.fillStyle = on ? `rgba(${color},1)` : `rgba(${color},0.07)`;
			context.shadowColor = `rgba(${color},${on ? 0.9 : 0})`;
			context.shadowBlur = on ? 10 : 0;
			context.beginPath();
			context.arc(x + column, y + row, pitch * 0.36, 0, Math.PI * 2);
			context.fill();
		}
	}
	context.shadowBlur = 0;
}
