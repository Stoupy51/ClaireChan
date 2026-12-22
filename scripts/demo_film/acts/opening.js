// Act 1: the terminal waits while the clock runs, then its question leaves it as light and reaches the user through Claire
import { centre, pop } from "../motion.js";
import { H, W, led, random } from "../space.js";
import { GOLD, actor, add, canvasLayer, caption, clamp, easeInOut, easeOut, glow, ground, head, leave, show, span, stream, title } from "../stage.js";
import { terminalWindow } from "../terminal.js";

// The second of terminal/session.cast where the permission dialog of the push is drawn
export const DIALOG_AT = 26.5;
export const OPENING_FLOOR = { glow: GOLD, horizon: 700, glyphs: "never out of reach of your Claude git push 1. Yes 2. No ", lightX: 2, lightZ: 5, spread: 8 };
export const cues = [[0.15, "tick"], [0.55, "tick"], [0.95, "tick"], [1.35, "tick"], [1.75, "tick"], [2.25, "whoosh"], [3.0, "wake"], [3.95, "pop"]];

export async function opening(stage) {
	ground(stage, OPENING_FLOOR);
	const clock = canvasLayer(stage);
	const frame = await terminalWindow(stage, { until: DIALOG_AT, left: 240, top: 150, fontSize: 17 });
	frame.classList.add("stand", "mirror");
	const since = add(stage, `<div class="soft-line" style="left:1300px;top:560px;font-size:46px;color:var(--muted)">since 14:02</div>`);
	leave(caption(stage, "Claude Code is waiting for you.", 0.5), 2.3);

	// The lines of the dialog that waits, once xterm has drawn them
	let rows = [];
	let first = -1;
	while (first < 0) {
		await new Promise((resolve) => setTimeout(resolve, 50));
		rows = [...frame.querySelectorAll(".xterm-rows > div")];
		first = rows.findIndex((row) => row.textContent.includes("Do you want to"));
	}
	const [top, bottom] = [rows[first].getBoundingClientRect(), rows[first + 3].getBoundingClientRect()];
	const ring = add(stage, `<div class="halo" style="left:${top.left - 16}px;top:${top.top - 10}px;width:520px;height:${bottom.bottom - top.top + 20}px;border-radius:14px;border:3px solid var(--key)"></div>`);

	const claire = actor(stage, ["hello"], "z-index:5");
	const air = canvasLayer(stage, 6);
	leave(title(stage, `Never out<br>of reach<br><span class="soft" style="font-size:0.52em">of your</span> <span class="key">Claude.</span>`, "left:120px;top:90px;--size:200px", 3.2), 5.5);
	const bubble = add(stage, `<div class="bubble" style="right:560px;top:330px;z-index:7">Can I push the fix?</div>`);
	pop(bubble, 3.9);
	leave(bubble, 5.5);

	const next = random(17);
	const sources = [
		...Array.from({ length: 90 }, () => [1290 + next() * 430, 270 + next() * 200]),
		...Array.from({ length: 90 }, () => [top.left + next() * 500, top.top + next() * (bottom.bottom - top.top)]),
	];
	const face = head(1400, 700);

	stage.seek = (second) => {
		const minutes = 2 + Math.round(clamp(second / 2.1) * 45);
		clock.clearRect(0, 0, W, H);
		led(clock, `14:${String(minutes).padStart(2, "0")}`, { x: 1290, y: 250, size: 250, color: "255,55,55", pitch: 10 });
		show(clock.canvas, 1 - span(second, 2.2, 2.7));
		show(since, span(second, 0.7, 1.0) * (1 - span(second, 2.1, 2.5)));
		show(ring, span(second, 1.4, 1.8) * (1 - span(second, 2.4, 2.8)) * (0.75 + 0.25 * Math.sin(second * 9)));

		const pushed = easeInOut(span(second, 2.3, 3.5));
		frame.style.transform = `translate(${-520 * pushed}px, ${-40 * pushed}px) perspective(2400px) rotateY(${9 + 14 * pushed}deg) scale(${1 - 0.45 * pushed})`;
		frame.style.filter = `blur(${5 * pushed}px) brightness(${1 - 0.5 * pushed})`;
		show(frame, 1 - span(second, 2.9, 3.8));

		air.clearRect(0, 0, W, H);
		stream(air, second, 2.15, sources, (random) => [face[0] + (random() - 0.5) * 160, face[1] + (random() - 0.3) * 260], { duration: 1.0 });
		glow(air, face, 460, 0.75 * Math.sin(Math.PI * span(second, 2.85, 4.1)), "255,200,130");
		const formed = span(second, 2.95, 3.6);
		claire.place(1400, 700, { hello: 1 }, { drop: 50 * (1 - easeOut(formed)), opacity: formed });
	};
	return [];
}

