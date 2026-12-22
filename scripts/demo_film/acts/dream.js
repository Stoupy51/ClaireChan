// Act 4: the correction and the dream, so that one is seen to lead to the other: night starts falling around Claire while the new rule
// is still read, she closes her eyes and glides to the middle, and the rules lift off the list to become the memories she dreams of
import { animate, words } from "../motion.js";
import { H, W, canvas, random, stars } from "../space.js";
import { NIGHT_BLUE, add, easeInOut, eveningFloor, glow, ground, leave, mix, motes, span, tail, title } from "../stage.js";

const claire = (pose, style) => `<img class="cutout" src="/skin/${pose}.png" style="position:absolute;${style}">`;

export const RULES = ["Commit messages in English", "Tabs, never spaces", "Ask before a force push", "Tests through the public API"];
export const cues = [
	[1.5, "sparkle"], [2.2, "land"], [2.4, "night"], [3.8, "swish"], [4.0, "swish"], [5.1, "dream"], [6.6, "merge"], [7.8, "sparkle"],
	[8.5, "star"], [8.75, "star"], [9.0, "star"], [9.25, "star"], [9.5, "whoosh"], [10.1, "sunrise"],
];

// Where her face sits once in the middle, how far right of it she starts, and the stars her memories end as
const HEAD = [960, 736];
const SHIFT = 493;
const STARS = [[1180, 250], [1290, 190], [1400, 235], [1460, 150], [1330, 330]];
// A memory lifts at `lift` from `rest` (below the frame without one) to its `slot`, around her head and clear of her face
const MEMORIES = [
	{ text: RULES[0], rest: [130, 560], lift: 3.8, slot: [560, 560], star: STARS[0] },
	{ text: "No em-dash in docs", rest: [640, 500], lift: 4.0, slot: [1350, 560], star: STARS[2] },
	{ text: "no em-dashes, ever", lift: 4.6, slot: [1400, 780] },
	{ text: "used the blue theme once", lift: 4.8, slot: [520, 780] },
];

// The night around her, redrawn as it spreads: scaling a drawn canvas would show its edges
function halo(context, x, grown) {
	context.clearRect(0, 0, W, H);
	context.save();
	context.translate(x, 700);
	context.scale(1.35 * grown, grown);
	const light = context.createRadialGradient(0, 0, 0, 0, 0, 720);
	light.addColorStop(0, "rgba(40,58,150,0.98)");
	light.addColorStop(0.55, "rgba(16,22,70,0.95)");
	light.addColorStop(1, "rgba(8,10,30,0)");
	context.fillStyle = light;
	context.fillRect(-720, -720, 1440, 1440);
	context.restore();
}

// On a canvas of its own, whose CSS glow follows the bitten shape: a glow drawn before the bite would show the bite as a dark disc
function crescent(context) {
	context.canvas.style.filter = "drop-shadow(0 0 14px rgba(247,231,166,0.85)) drop-shadow(0 0 34px rgba(247,231,166,0.45))";
	context.fillStyle = "#f7e7a6";
	context.beginPath();
	context.arc(420, 220, 62, 0, Math.PI * 2);
	context.fill();
	context.globalCompositeOperation = "destination-out";
	context.beginPath();
	context.arc(450, 200, 58, 0, Math.PI * 2);
	context.fill();
}

// Where memory `index` is at `second`, its size, tilt, opacity and blur: a slow weightless drift, never a merry-go-round
function drift(memory, index, second, size) {
	const rest = memory.rest ? [memory.rest[0] + size[0] / 2, memory.rest[1] + size[1] / 2] : [memory.slot[0], H + 60];
	const fresh = index === 1;
	const lifted = easeInOut(span(second, memory.lift, memory.lift + 1.7));
	const arc = [(rest[0] + memory.slot[0]) / 2, Math.min(rest[1], memory.slot[1]) - 90];
	let place = mix(mix(rest, arc, lifted), mix(arc, memory.slot, lifted), lifted);
	place = [place[0] + Math.sin(second * 1.1 + index * 2.1) * 9 * lifted, place[1] + Math.sin(second * 1.6 + index) * 11 * lifted];
	let scale = memory.rest ? 1 : 0.35 + 0.65 * lifted;
	let tilt = Math.sin(second * 0.9 + index * 1.7) * 2 * lifted;
	let opacity = memory.rest ? 1 : span(second, memory.lift, memory.lift + 0.5);
	let blur = 0;

	// The new rule comes out of the sentence that was just said, and lands beside the list
	if (fresh) {
		const landed = easeInOut(span(second, 1.5, 2.15));
		place = mix(mix([700, 345], place, landed), place, lifted);
		scale = 0.7 + 0.42 * landed - 0.12 * lifted;
		tilt += -5 * landed * (1 - lifted);
		opacity = span(second, 1.5, 1.7);
	}
	// Its twin glides into it
	if (index === 2) {
		const merge = easeInOut(span(second, 6.5, 7.3));
		place = mix(place, MEMORIES[1].slot, merge);
		opacity *= 1 - span(second, 7.05, 7.3);
	}
	// The useless one floats off and dissolves
	if (index === 3) {
		const gone = span(second, 6.7, 7.9);
		place = [place[0] - 50 * gone, place[1] - 90 * gone];
		blur = 6 * gone;
		opacity *= 1 - gone;
	}
	// The ones kept condense into stars
	if (memory.star) {
		const condensed = easeInOut(span(second, 7.8, 8.8));
		place = mix(place, memory.star, condensed);
		scale *= 1 - 0.85 * condensed;
		opacity *= 1 - span(condensed, 0.55, 0.95);
	}
	return { place, scale, tilt, opacity, blur };
}

// The light each moving memory leaves behind, and the glow of a merge
function trails(context, second, sizes) {
	MEMORIES.forEach((memory, index) => {
		const place = (moment) => drift(memory, index, moment, sizes[index]).place;
		const flying = span(second, memory.lift, memory.lift + 0.3) * (1 - span(second, memory.lift + 1.4, memory.lift + 1.8));
		const condensing = memory.star ? span(second, 7.8, 8.1) * (1 - span(second, 8.6, 8.9)) : 0;
		if (flying + condensing > 0) tail(context, place, second, 0.8 * (flying + condensing));
		if (memory.star) glow(context, place(second), 46, 0.9 * span(second, 8.2, 8.8) * (1 - span(second, 8.8, 9.0)));
	});
	const merged = span(second, 7.1, 7.9);
	if (merged > 0 && merged < 1) glow(context, drift(MEMORIES[1], 1, second, sizes[1]).place, 90 + 150 * merged, 0.8 * Math.sin(Math.PI * merged));
}

// The stars link one after the other, then streak into her head, which flashes into the morning
function constellation(context, second) {
	const streak = (point) => (moment) => mix(point, [HEAD[0], HEAD[1] - 90], easeInOut(span(moment, 9.5, 10.15)));
	const pulled = easeInOut(span(second, 9.5, 10.15));
	const points = STARS.map((point) => streak(point)(second));
	if (pulled > 0 && pulled < 1) for (const point of STARS) tail(context, streak(point), second, 0.8);
	const linked = span(second, 8.7, 9.45) * (points.length - 1);
	if (linked > 0 && pulled < 1) {
		context.strokeStyle = "rgba(255,231,160,0.75)";
		context.lineWidth = 2;
		context.setLineDash([8, 7]);
		context.beginPath();
		context.moveTo(...points[0]);
		for (let index = 1; index <= Math.ceil(linked); index++) context.lineTo(...mix(points[index - 1], points[index], Math.min(1, linked - index + 1)));
		context.stroke();
		context.setLineDash([]);
	}
	const next = random(5);
	points.forEach((point, index) => {
		const born = span(second, index === 0 || index === 2 ? 8.65 : 8.45 + index * 0.08, 8.95) * (1 - span(second, 10.1, 10.25));
		const size = 5 + next() * 4;
		glow(context, point, size * 6, 0.75 * born);
		context.fillStyle = `rgba(255,246,208,${born})`;
		context.beginPath();
		context.arc(...point, size * born, 0, Math.PI * 2);
		context.fill();
	});
	const flash = span(second, 10.0, 10.9);
	if (flash > 0) glow(context, [HEAD[0], HEAD[1] - 90], 120 + 620 * flash, Math.sin(Math.PI * Math.min(0.85, flash)), "255,188,110");
}

export async function dream(stage) {
	// The floor of the evening, then the one of the night over it
	const evening = eveningFloor(stage);
	const night = ground(stage, { glow: NIGHT_BLUE, horizon: 760, lightZ: 5, spread: 6 });
	const spread = canvas(stage);
	const sky = canvas(stage);
	sky.ellipse(960, 600, 800, 560, 0, 0, Math.PI * 2);
	sky.clip();
	stars(sky, { count: 260, seed: 21, top: 40, bottom: 1000 });
	const moon = canvas(stage);
	crescent(moon);
	const air = canvas(stage);
	air.canvas.style.zIndex = "4";

	const awake = add(stage, claire("thinking", "right:20px;bottom:-8px;height:640px;z-index:5"));
	const asleep = add(stage, claire("idle_blink", "right:20px;bottom:-8px;height:640px;z-index:5"));
	const cards = MEMORIES.map((memory) => add(stage, `<div class="memory solid" style="left:0;top:0;z-index:6">${memory.text}</div>`));
	const older = RULES.slice(1).map((rule, index) => add(stage, `<div class="memory solid" style="left:${136 + index * 6}px;top:${622 + index * 62}px">${rule}</div>`));
	const heading = title(stage, `Correct her <span class="key">once.</span>`, "left:110px;top:80px;--size:118px", 0.1);
	const said = add(stage, `<div class="said" style="bottom:auto;top:300px;left:110px;right:auto;text-align:left;font-size:76px">"No em-dashes in my docs. <span class="key">Ever.</span>"</div>`);
	words(said, 0.3, { stagger: 0.16, dim: true });
	const counter = add(stage, `<div class="counter" style="left:136px;top:860px">memory · <b>41</b> rules</div>`);
	animate(counter, [{ opacity: 0 }, { opacity: 1 }], 0.1, 0.4);
	for (const element of [heading, said, counter]) leave(element, 4.3, 0.7);
	const line = add(stage, `<div class="soft-line" style="left:0;right:0;top:36px;text-align:center;font-size:90px;color:#fff6d8">She dreams on it.</div>`);
	words(line, 5.1, { stagger: 0.12 });
	animate(line, [{ opacity: 1 }, { opacity: 0 }], 10.0, 0.5);
	const front = canvas(stage);
	front.canvas.style.zIndex = "7";

	const sizes = cards.map((card) => [card.offsetWidth, card.offsetHeight]);
	stage.seek = (second) => {
		counter.querySelector("b").textContent = second >= 2.15 ? "41" : "40";
		const fallen = easeInOut(span(second, 2.4, 5.2));
		const glided = easeInOut(span(second, 3.3, 5.4));
		const shift = SHIFT * (1 - glided);
		for (const layer of evening) layer.style.opacity = String(1 - fallen);
		for (const layer of night) layer.style.opacity = String(fallen);
		spread.canvas.style.opacity = String(fallen);
		halo(spread, HEAD[0] + shift, 0.35 + 0.65 * fallen);
		Object.assign(sky.canvas.style, { opacity: fallen, translate: `${shift}px 0` });
		const risen = easeInOut(span(second, 4.6, 6.2));
		Object.assign(moon.canvas.style, { opacity: risen * (1 - span(second, 10.0, 10.5)), translate: `0 ${420 * (1 - risen)}px` });

		const entered = 1 - (1 - span(second, 0, 0.45)) ** 3;
		const closed = span(second, 2.9, 3.4);
		for (const [picture, opacity] of [[awake, 1 - span(closed, 0.5, 1)], [asleep, span(closed, 0, 0.7)]]) {
			// Her breath, slower once she sleeps
			Object.assign(picture.style, { opacity, translate: `${-SHIFT * glided}px ${Math.sin(second * 1.8) * 4 * closed}px` });
		}

		cards.forEach((card, index) => {
			const { place, scale, tilt, opacity, blur } = drift(MEMORIES[index], index, second, sizes[index]);
			const appeared = index === 0 ? entered : 1;
			card.style.transform = `translate(${place[0] - sizes[index][0] / 2}px, ${place[1] - sizes[index][1] / 2}px) rotate(${tilt}deg) scale(${scale})`;
			Object.assign(card.style, { opacity: opacity * appeared, filter: `blur(${blur}px)` });
		});
		older.forEach((card, index) => {
			card.style.opacity = String((0.82 - index * 0.18) * entered * (1 - span(second, 3.5 + index * 0.15, 4.4 + index * 0.15)));
		});

		air.clearRect(0, 0, W, H);
		motes(air, second, [HEAD[0] + shift, HEAD[1] + 200], { from: 2.3, to: 8.8, count: 70 });
		trails(air, second, sizes);
		front.clearRect(0, 0, W, H);
		constellation(front, second);
	};
	return [];
}

