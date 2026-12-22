// Act 3: the room scatters into a neon city, the one terminal becomes five jobs and their sister sessions, and all of them land in the
// phone as the rows of its list, where the user answers one and sees what they use, until it all blows off towards the next act
import { words } from "../motion.js";
import { H, W, canvas, city, dotsOf, random, stars } from "../space.js";
import {
	NEON, actor, add, arc, canvasLayer, caption, clamp, easeInOut, easeOut, eveningFloor, glow, ground, leave, lerp, loaded, mix, roomPicture,
	show, span, stream, tail, title,
} from "../stage.js";
import { terminalWindow } from "../terminal.js";
import { DIALOG_AT } from "./opening.js";

export const cues = [
	[0.1, "rise"], [0.7, "land"], [1.2, "swish"], [1.4, "blip"], [1.58, "blip"], [1.76, "blip"], [1.94, "blip"], [2.8, "blip"], [3.0, "blip"],
	[4.4, "whoosh"], [5.2, "land"], [5.4, "land"], [5.6, "land"], [7.2, "sparkle"], [8.2, "notify"], [9.15, "click"], [9.3, "swish"],
	[11.2, "click"], [11.25, "done"], [12.0, "swish"], [13.0, "pop"], [13.45, "pop"], [13.9, "pop"], [16.4, "whoosh"], [17.0, "rise"],
];

const JOBS = [
	{ name: "Fix the export bug", step: "Bash(git push) done", done: 100, hue: "#2fb36a", at: [760, 390] },
	{ name: "Translate the docs", step: "Edit(docs/fr/guide.md)", done: 72, hue: "#58f0ff", at: [1190, 330] },
	{ name: "Review PR #173", step: "Bash(gh pr diff 173)", done: 40, hue: "#ff5fd2", at: [1240, 610] },
	{ name: "Refactor the parser", step: "Update(src/parser.py)", done: 55, hue: "#ffcf4d", at: [1500, 465] },
	{ name: "Write the tests", step: "Bash(pytest) 128 passed", done: 90, hue: "#6f8bff", at: [770, 600] },
];
const SISTERS = [
	{ name: "Check the French wording", step: "Grep(docs/fr)", done: 64, hue: "#ff5fd2", at: [1035, 862] },
	{ name: "Profile the old parser", step: "Bash(pyinstrument parser.py)", done: 35, hue: "#ff5fd2", at: [1500, 862] },
];
const job = ({ name, step, done, hue }, width = 380) =>
	`<div class="job" style="--hue:${hue};left:0;top:0;width:${width}px;z-index:3">${name}<small>${step}</small><div class="bar"><i style="width:${done}%"></i></div></div>`;
// Where each block of the consumption page lands once lifted out of the phone, and how much larger
const LIFTS = [{ left: 730, top: 270, zoom: 1.5 }, { left: 1320, top: 270, zoom: 1.45 }, { left: 1320, top: 545, zoom: 1.45 }];
// The phone's three places: x, y, size and turn, always turned towards the middle of the stage
const LIST = [1000, 90, 1, -25];
const ASKED = [745, 30, 1.13, -11];
const USAGE = [170, 45, 1.08, 21];
// Seen from this far, in px of the phone
const DEPTH = 1600;
// From the face to the back, 2px apart, those of both rims catching the light
const EDGES = Array.from({ length: 30 }, (_, index) => `<i class="edge ${index === 29 ? "back" : index < 3 || index > 25 ? "rim" : ""}" style="transform:translateZ(${-2 * (index + 1)}px)"></i>`).join("");
const KEYS = [[423, 250, 130], [-15, 190, 60], [-15, 280, 100], [-15, 395, 100]].map(([left, top, height]) => `<i class="key" style="left:${left}px;top:${top}px;height:${height}px"></i>`).join("");

const neon = (stage) => ground(stage, {
	glow: NEON, horizon: 690, lightX: 1, lightZ: 6, spread: 9,
	paint: (context) => {
		stars(context, { count: 160, bottom: 420, seed: 11 });
		city(context, { horizon: 690 });
		// Darkens the top of the city, where the titles sit, or their thin italic drowns in the lit windows
		const scrim = context.createLinearGradient(0, 0, 0, 420);
		scrim.addColorStop(0, "rgba(4,2,10,0.85)");
		scrim.addColorStop(1, "rgba(4,2,10,0)");
		context.fillStyle = scrim;
		context.fillRect(0, 0, W, 420);
	},
});

// Every dot of the room flies to a lit window of the city, the ones left over fading as they rise
async function scattering(stage) {
	const context = canvasLayer(stage);
	const lit = canvas(document.createElement("div"));
	city(lit, { horizon: 690 });
	const pixels = lit.getImageData(0, 0, W, 690).data;
	const windows = [];
	for (let y = 4; y < 690; y += 9) {
		for (let x = 4; x < W; x += 9) {
			const at = (y * W + x) * 4;
			if (pixels[at + 3] > 90 && Math.max(pixels[at], pixels[at + 1], pixels[at + 2]) > 110) windows.push([x, y, `rgb(${pixels[at]},${pixels[at + 1]},${pixels[at + 2]})`]);
		}
	}
	const next = random(43);
	const dots = dotsOf(await loaded("generated/room-22.png"), { cell: 8, gain: 1.15 }).sort((one, other) => one[0] - other[0]);
	windows.sort((one, other) => one[0] - other[0]);
	const step = dots.length / windows.length;
	const bound = new Map(windows.map((window, index) => [Math.floor(index * step), window]));
	const moves = dots.map((dot, index) => [...dot, bound.get(index), next() * 0.45]);
	return { layer: context.canvas, fly: (second) => {
		context.clearRect(0, 0, W, H);
		if (second > 1.9) return;
		for (const [x, y, radius, color, window, delay] of moves) {
			const share = easeInOut(span(second, delay, delay + 0.9));
			context.globalAlpha = (window ? 1 : 1 - share) * (1 - 0.35 * span(second, 0, 0.3));
			context.fillStyle = window && share > 0.5 ? window[2] : color;
			const size = radius * 1.7;
			const [toX, toY] = window ?? [x, y - 90];
			context.fillRect(lerp(x, toX, share) - size / 2, lerp(y, toY, share) - size / 2, size, size);
		}
		context.globalAlpha = 1;
	} };
}

const pageReady = (frame) => new Promise((resolve) => {
	const poll = () => (frame.contentWindow?.__ready ? resolve() : setTimeout(poll, 50));
	poll();
});

// Where a box of a page inside the phone shows on the stage, as its middle and size: a probe laid over it goes through the turn
function onStage(frame, box) {
	const probe = add(frame.parentElement, `<div style="position:absolute;left:${box.left}px;top:${box.top}px;width:${box.width}px;height:${box.height}px"></div>`);
	const { left, top, width, height } = probe.getBoundingClientRect();
	probe.remove();
	return [left + width / 2, top + height / 2, width, height];
}

export async function jobs(stage) {
	const night = neon(stage);
	const morning = eveningFloor(stage);
	const room = canvasLayer(stage);
	await roomPicture(room);
	const vignette = add(stage, `<div class="layer vignette"></div>`);
	const dots = await scattering(stage);
	const terminal = await terminalWindow(stage, { until: DIALOG_AT, left: 330, top: 230, fontSize: 16 });
	const under = canvasLayer(stage);
	const claire = actor(stage, ["happy", "present", "thinking"], "z-index:5");

	const handset = add(stage, `<div class="handset" style="z-index:4"><div class="phone">${EDGES}${KEYS}<div class="screen">
		<div class="status"><span>9:41</span><span class="island"></span><span>5G<span class="battery"><i></i></span></span></div>
		<div class="pages">${["list", "asked", "usage"].map((scene) => `<iframe src="/?scene=${scene}"></iframe>`).join("")}</div>
	</div></div></div>`);
	const phone = handset.firstElementChild;
	const place = ([x, y, scale, turn], roll = 0) => {
		handset.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
		phone.style.transform = `perspective(${DEPTH}px) rotateY(${turn}deg) rotate(${roll}deg)`;
	};
	const [list, asked, usage] = handset.querySelectorAll("iframe");
	const notice = add(handset.querySelector(".screen"), `<div class="chip" style="left:12px;right:12px;top:62px;border-radius:24px;padding:14px 20px;font-size:19px;line-height:1.3"><span style="color:var(--alarm)">●</span> Claire · Review PR #173<br><span style="font-weight:500;color:var(--muted)">Tests pass. Can I merge it?</span></div>`);

	const cards = JOBS.map((item) => add(stage, job(item)));
	const sisters = SISTERS.map((item) => add(stage, job(item, 345)));
	const label = add(stage, `<div class="soft-line" style="left:1230px;top:778px;width:400px;text-align:center;font-size:36px;z-index:3">sister sessions</div>`);
	const heading = title(stage, `Run five jobs.<br><span class="soft key" style="font-size:0.75em">Follow them anywhere.</span>`, "left:0;top:0;--size:136px;transform-origin:0 0;z-index:3", 1.4);
	leave(caption(stage, "Same sessions. In your pocket.", 5.8, "left:640px;z-index:6"), 7.0);
	leave(caption(stage, "Sister sessions too.", 7.3, "left:640px;z-index:6"), 8.7);
	leave(caption(stage, "Answer from the couch.", 10.1, "left:1250px;bottom:auto;top:500px;transform:none;font-size:52px;z-index:6"), 11.9);
	leave(caption(stage, "And see what they use.", 14.6, "left:1310px;z-index:8"), 16.4);
	await Promise.all([list, asked, usage].map(pageReady));

	// The list's rows, each empty until its card lands in it
	place(LIST);
	const [noticeX, noticeY] = (({ left, top, width, height }) => [left + width / 2, top + height / 2])(notice.getBoundingClientRect());
	const rows = new Map([...list.contentDocument.querySelectorAll("#list .item, #children .item")].map((row) => [row.querySelector(".label").textContent, row]));
	const sizes = [...cards, ...sisters].map((card) => [card.offsetWidth, card.offsetHeight]);
	const flights = [...JOBS, ...SISTERS].map((item) => {
		const row = rows.get(item.name);
		if (!row) throw new Error(`the list shows no ${item.name}`);
		return { row, to: onStage(list, row.getBoundingClientRect()) };
	});
	// On the screen itself, so that it turns with the phone
	const section = list.contentDocument.getElementById("children").getBoundingClientRect();
	const ring = add(list.parentElement, `<div class="halo" style="left:${section.left + 4}px;top:${section.top}px;width:${section.width - 8}px;height:${section.height}px;border-radius:18px;border:3px solid var(--key);box-shadow:0 0 30px rgba(255,210,63,0.55)"></div>`);

	place(ASKED);
	const button = [...asked.contentDocument.querySelectorAll("button")].find((candidate) => /allow|yes/i.test(candidate.textContent));
	if (!button) throw new Error("the asked page shows no button to allow");
	const [pressX, pressY] = onStage(asked, button.getBoundingClientRect());

	place(USAGE);
	const blocks = [...usage.contentDocument.querySelectorAll("#consumption-body .card")].slice(0, LIFTS.length);
	if (!blocks.length) throw new Error("the consumption page shows no block");
	const [width, height] = [usage.offsetWidth, usage.offsetHeight];
	const lifted = [];
	for (const [index, block] of blocks.entries()) {
		const box = block.getBoundingClientRect();
		// Taller than the phone's screen, whose bottom cuts the last block
		const long = height + 300;
		const clip = `inset(${box.top}px ${width - box.right}px ${long - box.bottom}px ${box.left}px round ${getComputedStyle(block).borderRadius})`;
		const copy = add(stage, `<div class="lifted" style="z-index:7"><iframe src="/?scene=usage" style="width:${width}px;height:${long}px;clip-path:${clip}"></iframe></div>`);
		await pageReady(copy.firstElementChild);
		const { left, top, zoom } = LIFTS[index];
		const middle = [box.left + box.width / 2, box.top + box.height / 2];
		const [x, y, , tall] = onStage(usage, box);
		const shown = tall / box.height;
		lifted.push({ copy, middle, from: [x - middle[0] * shown, y - middle[1] * shown, shown], to: [left - box.left * zoom, top - box.top * zoom, zoom], size: [left, top, box.width * zoom, box.height * zoom] });
	}

	const air = canvasLayer(stage, 9);
	const terminalSize = [terminal.offsetWidth, terminal.offsetHeight];
	const next = random(29);
	const dust = lifted.flatMap(({ size: [left, top, wide, tall] }) => Array.from({ length: 60 }, () => [left + next() * wide, top + next() * tall]))
		.concat(Array.from({ length: 70 }, () => [USAGE[0] + next() * 430, USAGE[1] + next() * 900]));

	stage.seek = (second) => {
		const scattered = span(second, 0, 0.25);
		show(room.canvas, 1 - scattered);
		show(vignette, 1 - scattered);
		dots.fly(second);
		show(dots.layer, scattered * (1 - span(second, 1.35, 1.8)));
		const gone = span(second, 16.5, 17.7);
		for (const layer of night) show(layer, span(second, 1.0, 1.7) * (1 - gone));
		for (const layer of morning) show(layer, span(second, 16.7, 17.9));

		under.clearRect(0, 0, W, H);
		air.clearRect(0, 0, W, H);

		// The window folds into the card of its job
		const folded = easeInOut(span(second, 0.2, 1.0));
		const home = [JOBS[0].at[0] + sizes[0][0] / 2, JOBS[0].at[1] + sizes[0][1] / 2];
		const middle = arc([330 + terminalSize[0] / 2, 230 + terminalSize[1] / 2], home, folded, 80);
		terminal.style.transform = `translate(${middle[0] - 330 - terminalSize[0] / 2}px, ${middle[1] - 230 - terminalSize[1] / 2}px) scale(${lerp(1, sizes[0][0] / terminalSize[0], folded)}, ${lerp(1, sizes[0][1] / terminalSize[1], folded)})`;
		show(terminal, 1 - span(second, 0.65, 1.0));

		const sliding = easeInOut(span(second, 0.2, 1.5));
		const away = easeInOut(span(second, 4.3, 5.2));
		claire.place(
			lerp(lerp(1600, 390, sliding), -250, away), lerp(560, 660, sliding),
			{ happy: 1 - span(second, 0.6, 0.9), present: span(second, 0.6, 0.9) },
			{ opacity: 1 - away, drop: Math.sin(second * 1.7) * 3 },
		);
		// What blows off gathers into her, right where the next act has her
		if (second > 16) claire.place(1453, 640, { thinking: 1 }, { opacity: easeInOut(span(second, 16.9, 17.8)) });

		// The cards split off the first one, then each lands as its row of the phone's list
		[...cards, ...sisters].forEach((card, index) => {
			const item = [...JOBS, ...SISTERS][index];
			const [width, height] = sizes[index];
			const spot = [item.at[0] + width / 2, item.at[1] + height / 2];
			const source = index < JOBS.length ? home : [JOBS[2].at[0] + 190, JOBS[2].at[1] + 65];
			const born = index === 0 ? 0.65 : index < JOBS.length ? 1.2 + index * 0.18 : 2.8 + (index - JOBS.length) * 0.2;
			const split = (moment) => arc(source, spot, easeOut(span(moment, born, born + 0.65)), index < JOBS.length ? 110 : 0);
			const lands = 4.75 + index * 0.13;
			const landing = (moment) => arc(split(moment), flights[index].to, easeInOut(span(moment, lands, lands + 0.7)), 90);
			const landed = easeInOut(span(second, lands, lands + 0.7));
			const float = [Math.sin(second * 1.2 + index * 2.1) * 7 * (1 - landed), Math.sin(second * 1.5 + index) * 9 * (1 - landed)];
			const [x, y] = landing(second);
			const scale = lerp(index === 0 ? 1 : lerp(0.25, 1, easeOut(span(second, born, born + 0.65))), flights[index].to[2] / width, landed);
			const squash = lerp(1, Math.min(1, (flights[index].to[3] / height) / (flights[index].to[2] / width)), landed);
			card.style.transform = `translate(${x - width / 2 + float[0]}px, ${y - height / 2 + float[1]}px) scale(${scale}, ${scale * squash})`;
			show(card, span(second, born, born + 0.25) * (1 - span(landed, 0.7, 1)));
			// Over the phone once it flies to its row
			card.style.zIndex = second > lands ? "6" : "3";
			card.querySelector(".bar i").style.width = `${Math.max(4, item.done - 30 + 30 * span(second, born, born + 4))}%`;
			flights[index].row.style.opacity = String(span(landed, 0.7, 1));
			if (index > 0 && second > born && second < born + 0.65) tail(air, split, second, 0.8);
			if (second > lands && second < lands + 0.7) tail(air, landing, second, 0.8);
			glow(air, flights[index].to, 90, 0.7 * Math.sin(Math.PI * span(second, lands + 0.55, lands + 1.0)));
		});

		// The threads from a job to its sisters
		const threads = 1 - span(second, 4.5, 4.9);
		SISTERS.forEach((item, index) => {
			const from = [JOBS[2].at[0] + 190, JOBS[2].at[1] + 128];
			const to = [item.at[0] + 172, item.at[1] + 2];
			const drawn = easeOut(span(second, 2.6 + index * 0.2, 3.2 + index * 0.2));
			if (drawn <= 0 || threads <= 0) return;
			const bend = (share) => mix(mix(from, [from[0], to[1] - 20], share), mix([from[0], to[1] - 20], to, share), share);
			under.strokeStyle = `rgba(255,150,225,${0.85 * threads})`;
			under.lineWidth = 3;
			under.beginPath();
			under.moveTo(...from);
			for (let step = 1; step <= 30; step++) under.lineTo(...bend((drawn * step) / 30));
			under.stroke();
			glow(under, bend(drawn), 26, 0.9 * threads, "255,170,230");
			glow(under, bend((second * 0.7 + index * 0.5) % 1), 14, drawn * threads, "255,210,240");
		});
		show(label, span(second, 3.1, 3.5) * threads);

		// The title steps aside for the phone, then makes room for what comes out of it
		const stepped = easeInOut(span(second, 4.3, 5.1));
		const back = easeInOut(span(second, 12.0, 12.8));
		heading.style.transform = `translate(${lerp(lerp(700, 110, stepped), 730, back)}px, ${lerp(lerp(60, 80, stepped), 70, back)}px) scale(${lerp(1, 0.62, stepped)})`;
		// Unseen while the phone crosses it
		show(heading, clamp(Math.abs(back - 0.5) * 8 - 3) * (1 - span(second, 16.4, 17.0)));

		const risen = easeOut(span(second, 4.2, 5.0));
		const answering = easeInOut(span(second, 9.3, 10.1));
		const measuring = easeInOut(span(second, 12.0, 12.9));
		const pose = LIST.map((value, index) => lerp(lerp(value, ASKED[index], answering), USAGE[index], measuring));
		pose[1] += 1150 * (1 - risen);
		// It swings upright as it comes up, then sways a little, which shows its thickness
		pose[3] += Math.sin(second * 1.1) * 3;
		place(pose, 6 * (1 - risen));
		handset.style.filter = `brightness(${1 - 0.45 * span(second, 13.0, 13.6)})`;
		show(handset, span(second, 4.2, 4.4) * (1 - span(second, 16.5, 17.1)));
		list.style.transform = `translateX(${-100 * answering}%)`;
		asked.style.transform = `translateX(${100 * (1 - answering) - 100 * measuring}%)`;
		usage.style.transform = `translateX(${100 * (1 - measuring)}%)`;
		show(ring, span(second, 7.2, 7.5) * (1 - span(second, 8.2, 8.5)) * (0.8 + 0.2 * Math.sin(second * 9)));

		const dropped = easeOut(span(second, 8.2, 8.65));
		notice.style.translate = `0 ${-90 * (1 - dropped)}px`;
		notice.style.scale = String(1 - 0.04 * Math.sin(Math.PI * span(second, 9.05, 9.3)));
		show(notice, dropped * (1 - span(second, 9.3, 9.55)));

		// A ring where the finger lands, on the notification then on Yes
		for (const [at, [x, y]] of [[9.15, [noticeX, noticeY]], [11.2, [pressX, pressY]]]) {
			const ripple = span(second, at, at + 0.7);
			if (ripple <= 0 || ripple >= 1) continue;
			glow(air, [x, y], 60, 0.9 * (1 - ripple), "255,210,63");
			air.strokeStyle = `rgba(255,210,63,${1 - ripple})`;
			air.lineWidth = 7 * (1 - ripple) + 1;
			air.beginPath();
			air.arc(x, y, 14 + 90 * easeOut(ripple), 0, Math.PI * 2);
			air.stroke();
		}
		const pointed = span(second, 10.5, 10.8) * (1 - span(second, 11.3, 11.6));
		glow(air, [pressX, pressY], 70, pointed * (0.45 + 0.25 * Math.sin(second * 10)), "255,210,63");

		lifted.forEach(({ copy, middle: [x, y], from, to }, index) => {
			const at = 13.0 + index * 0.45;
			const out = easeInOut(span(second, at, at + 0.7));
			const drift = Math.sin(second * 1.3 + index * 2) * 6 * out;
			// Each block leaves the screen turned as the phone is, and comes to face the camera
			const turned = `translate(${x}px, ${y}px) perspective(${DEPTH}px) rotateY(${pose[3] * (1 - out)}deg) translate(${-x}px, ${-y}px)`;
			copy.firstElementChild.style.transform = `translate(${lerp(from[0], to[0], out)}px, ${lerp(from[1], to[1], out) + drift}px) scale(${lerp(from[2], to[2], out)}) ${turned}`;
			show(copy, span(second, at, at + 0.15) * (1 - span(second, 16.4, 17.0)));
		});

		// Everything blows off to where the next act starts, her and the list of her rules
		stream(air, second, 16.35, dust, (random) => (random() < 0.6 ? [1453 + (random() - 0.5) * 220, 640 + random() * 320] : [130 + random() * 280, 560 + random() * 290]), { duration: 1.1 });
		glow(air, [1453, 736], 420, 0.6 * Math.sin(Math.PI * span(second, 16.9, 18.0)), "255,200,130");
	};
	words(label, 3.1);
	return [];
}

