// Act 2: the room builds itself around Claire, what is said flies into her, she works, asks, and the spoken yes presses the button
import { animate, centre, pop, words } from "../motion.js";
import { H, W, dotsOf, random } from "../space.js";
import {
	actor, add, arc, canvasLayer, caption, easeInOut, easeOut, glow, ground, head, leave, lerp, loaded, roomPicture, show, span, tail, title,
} from "../stage.js";
import { terminalWindow } from "../terminal.js";
import { DIALOG_AT, OPENING_FLOOR } from "./opening.js";

// The second of terminal/session.cast where the work starts showing
const WORK_AT = 14;
export const cues = [
	[0.1, "rise"], [1.2, "listen"], [3.9, "whoosh"], [4.45, "land"], [4.55, "swish"], [5.2, "type"], [6.0, "type"], [6.8, "type"],
	[7.6, "pop"], [8.65, "word"], [9.3, "whoosh"], [9.8, "click"], [9.9, "done"],
];
const person = (stage, pose) => `<img class="cutout" src="generated/${stage.dataset.who}-${pose}-11-cut.png">`;

// The dots of the room fly up from the floor, in a wave that spreads from Claire
async function assembly(stage) {
	const context = canvasLayer(stage);
	const next = random(41);
	const dots = dotsOf(await loaded("generated/room-22.png"), { cell: 8, gain: 1.15 })
		.map(([x, y, radius, color]) => [x, y, radius, color, x + (next() - 0.5) * 260, 730 + next() * 340, Math.hypot(x - 1500, y - 800) / 2600 + next() * 0.18]);
	return { layer: context.canvas, fly: (second) => {
		context.clearRect(0, 0, W, H);
		if (second > 1.7) return;
		for (const [x, y, radius, color, fromX, fromY, delay] of dots) {
			const share = easeOut(span(second, delay, delay + 0.75));
			if (share <= 0) continue;
			context.globalAlpha = Math.min(1, share * 2);
			context.fillStyle = color;
			const size = radius * (1.9 - 0.3 * share);
			context.fillRect(lerp(fromX, x, share) - size / 2, lerp(fromY, y, share) - size / 2, size, size);
		}
		context.globalAlpha = 1;
	} };
}

export async function voice(stage) {
	const floorLayers = ground(stage, OPENING_FLOOR);
	const room = canvasLayer(stage);
	await roomPicture(room);
	const dots = await assembly(stage);
	const vignette = add(stage, `<div class="layer vignette"></div>`);
	const reading = add(stage, `<div class="stand mirror" style="left:90px;bottom:230px;height:520px;filter:brightness(0.75) blur(1.5px)">${person(stage, "read")}</div>`);
	const talking = add(stage, `<div class="stand mirror" style="left:300px;bottom:110px;height:760px">${person(stage, "talk")}</div>`);
	const frame = await terminalWindow(stage, { until: WORK_AT, left: 330, top: 230, fontSize: 16 });
	const claire = actor(stage, ["hello", "thinking", "please", "happy"], "z-index:5");

	const heading = title(stage, `Say it from <span class="key">anywhere.</span>`, "left:110px;top:80px;--size:118px;transform-origin:0 0", 0.8);
	animate(heading, [{ scale: "1" }, { scale: "0.71" }], 4.2, 0.6);
	leave(heading, 10.9);
	const said = add(stage, `<div class="said"><span class="mic"></span>"Claire, fix the export bug and run the tests."</div>`);
	words(said, 1.2, { stagger: 0.27, dim: true });
	leave(caption(stage, "She works. She asks.", 5.3), 7.9);
	leave(caption(stage, "Answer out loud. Or just click.", 8.9), 10.9);

	const bubble = add(stage, `<div class="bubble" style="right:330px;top:170px;z-index:6">Tests pass. Can I push?<div class="choices"><span class="yes">Yes</span><span>No</span></div></div>`);
	pop(bubble, 7.6);
	leave(bubble, 10.5);
	const button = bubble.querySelector(".yes");
	const [yesX, yesY] = centre(button);
	const cursor = add(stage, `<div class="cursor" style="left:0;top:0;z-index:8"></div>`);
	const yes = add(stage, `<div class="soft-line" style="left:0;top:0;font-size:190px;color:var(--key);z-index:7">"Yes."</div>`);
	const yesSize = [yes.offsetWidth, yes.offsetHeight];

	// The words said, each on its own so that it can fly
	const flying = [...said.querySelectorAll("span:not(.mic)")].map((word) => {
		const box = word.getBoundingClientRect();
		const copy = add(stage, `<div class="soft-line" style="left:0;top:0;font-size:64px;z-index:6">${word.textContent}</div>`);
		return { copy, from: [box.left + box.width / 2, box.top + box.height / 2], size: [copy.offsetWidth, copy.offsetHeight] };
	});
	const air = canvasLayer(stage, 7);

	stage.seek = async (second) => {
		await frame.play(WORK_AT + span(second, 5.0, 7.5) * (DIALOG_AT - WORK_AT));
		const built = span(second, 1.4, 1.7);
		for (const layer of floorLayers) show(layer, 1 - span(second, 0.2, 1.2));
		show(room.canvas, built);
		show(vignette, built);
		dots.fly(second);
		show(dots.layer, 1 - built);

		const moved = easeInOut(span(second, 0.2, 1.5));
		const [x, height] = [lerp(1400, 1600, moved), lerp(700, 560, moved)];
		const faces = {
			hello: 1 - span(second, 0.6, 1.0),
			thinking: span(second, 0.6, 0.8) * (1 - span(second, 5.1, 5.35)),
			please: span(second, 4.9, 5.1) * (1 - span(second, 10.0, 10.25)),
			happy: span(second, 9.9, 10.1),
		};
		claire.place(x, height, faces, { drop: Math.sin(second * 1.7) * 3 });
		const face = head(x, height);

		const answered = span(second, 8.3, 8.7);
		const gone = span(second, 3.9, 4.5);
		show(talking, span(second, 0.5, 1.0) * (1 - gone) + answered * (1 - span(second, 10.1, 10.6)));
		talking.style.translate = `0 ${30 * (1 - easeOut(span(second, 0.5, 1.1)))}px`;
		show(reading, span(second, 4.2, 4.8) * (1 - answered));

		// The window comes out of her, then steps back while the yes is said
		const opened = easeOut(span(second, 4.5, 5.2));
		const window = [lerp(face[0] - 780, 0, opened), lerp(face[1] - 540, 0, opened)];
		const aside = span(second, 8.4, 8.8) * (1 - span(second, 10.3, 10.9));
		frame.style.transform = `translate(${window[0]}px, ${window[1]}px) scale(${lerp(0.06, 1, opened)})`;
		frame.style.filter = `brightness(${1 - 0.55 * aside})`;
		show(frame, span(second, 4.5, 4.7));
		said.querySelector(".mic").style.boxShadow = `0 0 0 ${0.12 + 0.08 * Math.sin(second * 11)}em rgba(255, 59, 59, 0.3)`;
		show(said, span(second, 1.0, 1.25) * (1 - span(second, 3.85, 3.95)));

		air.clearRect(0, 0, W, H);
		flying.forEach(({ copy, from, size }, index) => {
			const at = 3.9 + index * 0.035;
			const share = easeInOut(span(second, at, at + 0.55));
			const place = arc(from, face, share, 190);
			show(copy, share > 0 && share < 1 ? 1 : second >= 3.85 && second < at ? 1 : 0);
			copy.style.transform = `translate(${place[0] - size[0] / 2}px, ${place[1] - size[1] / 2}px) scale(${1 - 0.8 * share})`;
			if (share > 0 && share < 1) tail(air, (moment) => arc(from, face, easeInOut(span(moment, at, at + 0.55)), 190), second, 0.7);
		});
		glow(air, face, 300, 0.8 * Math.sin(Math.PI * span(second, 4.25, 4.9)));

		// The spoken yes lands on the button, where the click would
		const answer = (moment) => arc([860, 420], [yesX, yesY], easeInOut(span(moment, 9.3, 9.8)), 120);
		const size = lerp(1, 0.14, easeInOut(span(second, 9.3, 9.8))) * lerp(0.6, 1, easeOut(span(second, 8.65, 8.95)));
		const place = answer(second);
		yes.style.transform = `translate(${place[0] - yesSize[0] / 2}px, ${place[1] - yesSize[1] / 2}px) scale(${size})`;
		show(yes, span(second, 8.65, 8.85) * (1 - span(second, 9.7, 9.82)));
		if (second > 9.3 && second < 9.8) tail(air, answer, second, 0.9);
		const pointed = arc([yesX + 420, yesY + 470], [yesX + 16, yesY + 16], easeInOut(span(second, 8.9, 9.7)), 0);
		cursor.style.transform = `translate(${pointed[0] - 6}px, ${pointed[1] - 4}px)`;
		show(cursor, span(second, 8.9, 9.1) * (1 - span(second, 10.4, 10.7)));
		button.classList.toggle("pressed", second >= 9.8);
		const ripple = span(second, 9.8, 10.7);
		if (ripple > 0 && ripple < 1) {
			air.strokeStyle = `rgba(110,232,160,${1 - ripple})`;
			air.lineWidth = 8 * (1 - ripple) + 1;
			air.beginPath();
			air.arc(yesX, yesY, 40 + 380 * easeOut(ripple), 0, Math.PI * 2);
			air.stroke();
		}
	};
	return [];
}

