// The 12 shots of the demo film: each builds its stage, sets its motion from its first second, and returns the promises to wait for
import { animate, centre, enter, pop, travel, words } from "./motion.js";
import { H, W, canvas, city, floor, halftone, led, random, sparks, stars } from "./space.js";
import { terminalWindow } from "./terminal.js";

// Seconds each shot lasts, 47.5 in all; the video overlaps each with the next one for TRANSITION
export const DURATIONS = [2.5, 2.5, 3, 4, 4, 4, 4, 4, 4.5, 5, 4, 6];
export const TRANSITION = 0.4;
// The seconds of terminal/session.cast where the work starts showing and where the permission dialog of the push is drawn
const WORK_AT = 14;
const DIALOG_AT = 26.5;
const FONTS = ["40px Anton", "700 40px Unbounded", "800 40px 'Bricolage Grotesque'", "italic 40px 'Instrument Serif'", "italic 40px Fraunces", "40px 'Cascadia Mono'"];
const GOLD = [255, 150, 60];
const NIGHT_BLUE = [70, 110, 255];
const NEON = [190, 80, 255];

const add = (parent, markup) => {
	parent.insertAdjacentHTML("beforeend", markup);
	return parent.lastElementChild;
};
const isNight = (stage) => stage.dataset.look === "night";
const person = (stage, pose) => `<img class="cutout" src="generated/${stage.dataset.who}-${pose}-11-cut.png">`;
const claire = (pose, style) => `<img class="cutout" src="/skin/${pose}.png" style="position:absolute;${style}">`;
const loaded = (source) => new Promise((resolve, reject) => {
	const image = new Image();
	image.onload = () => resolve(image);
	image.onerror = () => reject(new Error(`${source} is missing`));
	image.src = source;
});

// The floor and the sky at night, the dot grid by day; paint draws what stands on the horizon first
function ground(stage, { paint, ...options }) {
	if (!isNight(stage)) {
		add(stage, `<div class="layer dotgrid"></div>`);
		return;
	}
	const context = canvas(stage);
	paint?.(context);
	floor(context, options);
	add(stage, `<div class="layer vignette"></div>`);
}

function title(stage, markup, style, at = 0.1) {
	const element = add(stage, `<h1 class="title" style="${style}">${markup}</h1>`);
	words(element, at);
	return element;
}

function caption(stage, text, at, style = "") {
	const element = add(stage, `<div class="caption" style="${style}">${text}</div>`);
	words(element, at, { stagger: 0.06 });
	return element;
}

async function room(stage) {
	if (!isNight(stage)) {
		add(stage, `<div class="layer dotgrid"></div>`);
		return;
	}
	const context = canvas(stage);
	halftone(context, await loaded("generated/room-22.png"), { cell: 8, gain: 1.15 });
	const shade = context.createLinearGradient(0, 0, 0, H);
	shade.addColorStop(0, "rgba(0,0,0,0.15)");
	shade.addColorStop(0.75, "rgba(0,0,0,0.35)");
	shade.addColorStop(1, "rgba(0,0,0,0.85)");
	context.fillStyle = shade;
	context.fillRect(0, 0, W, H);
	add(stage, `<div class="layer vignette"></div>`);
}

const sayAnywhere = (stage, size = 118, at = 0.1) => title(stage, `Say it from <span class="key">anywhere.</span>`, `left:110px;top:80px;--size:${size}px`, at);

async function shot1(stage) {
	ground(stage, { glow: GOLD, horizon: 700, glyphs: "Do you want to proceed? git push 1. Yes 2. No", lightZ: 4, spread: 7 });
	const clock = canvas(stage);
	const frame = await terminalWindow(stage, { until: DIALOG_AT, left: 240, top: 150, fontSize: 17, style: "transform:perspective(2400px) rotateY(9deg)" });
	frame.classList.add("stand", "mirror");
	add(stage, `<div class="soft-line" style="left:1300px;top:560px;font-size:46px;color:var(--muted)">since 14:02</div>`);
	caption(stage, "Claude Code is waiting for you.", 0.6);
	// The clock runs from 14:02 to 14:47 while the dialog waits
	stage.seek = (second) => {
		const minutes = 2 + Math.round(Math.min(1, second / 2.2) * 45);
		clock.clearRect(0, 0, W, H);
		led(clock, `14:${String(minutes).padStart(2, "0")}`, { x: 1290, y: 250, size: 250, color: isNight(stage) ? "255,55,55" : "20,20,20", pitch: 10 });
	};
	return [];
}

async function shot2(stage) {
	ground(stage, { glow: GOLD, horizon: 700, glyphs: "Never out of reach of your Claude", lightX: 2, lightZ: 5, spread: 8 });
	const frame = await terminalWindow(stage, { until: DIALOG_AT, left: -260, top: 300, fontSize: 17, style: "transform:scale(0.62) perspective(2400px) rotateY(14deg);filter:blur(5px) brightness(0.6);opacity:0.75" });
	frame.classList.add("stand", "mirror");
	animate(frame, [{ translate: "380px -120px", scale: "1.6", filter: "blur(0) brightness(1)" }, { translate: "0 0", scale: "1", filter: "blur(5px) brightness(0.6)" }], 0, 0.7);
	const hook = title(stage, `Never out<br>of reach<br><span class="soft" style="font-size:0.52em">of your</span> <span class="key">Claude.</span>`, "left:120px;top:90px;--size:200px", 0.35);
	if (isNight(stage)) {
		const box = hook.querySelector(".key").getBoundingClientRect();
		const specks = canvas(stage);
		sparks(specks, { left: box.left, top: box.top + box.height * 0.15, width: box.width, height: box.height * 0.7 });
		animate(specks.canvas, [{ opacity: 0, translate: "-60px 0" }, { opacity: 1, translate: "0 0" }], 1.1, 0.9);
	}
	travel(add(stage, claire("hello", "right:40px;bottom:-8px;height:700px")), 0.15, "0 720px", 0.6);
	pop(add(stage, `<div class="bubble" style="right:560px;top:330px">Can I push the fix?</div>`), 0.7);
	return [];
}

async function shot3(stage) {
	await room(stage);
	enter(add(stage, `<div class="stand mirror" style="left:360px;bottom:110px;height:760px">${person(stage, "talk")}</div>`), 0, { rise: 20 });
	enter(add(stage, claire("thinking", "right:60px;bottom:-8px;height:520px;opacity:0.96")), 0.3, { rise: 60 });
	sayAnywhere(stage);
	const said = add(stage, `<div class="said"><span class="mic"></span>"Claire, fix the export bug and run the tests."</div>`);
	words(said, 0.5, { stagger: 0.27, dim: true });
	return [];
}

async function shot4(stage) {
	await room(stage);
	add(stage, `<div class="stand mirror" style="left:90px;bottom:230px;height:520px;filter:brightness(0.75) blur(1.5px)">${person(stage, "read")}</div>`);
	const frame = await terminalWindow(stage, { until: WORK_AT, left: 330, top: 230, fontSize: 16 });
	enter(frame, 0, { rise: 60 });
	enter(add(stage, claire("please", "right:0;bottom:-8px;height:640px")), 0.1, { rise: 80 });
	pop(add(stage, `<div class="bubble" style="right:300px;top:150px">Tests pass. Can I push?<div class="choices"><span class="yes">Yes</span><span>No</span></div></div>`), 3.2);
	sayAnywhere(stage, 84, 0);
	caption(stage, "She works. She asks.", 0.4);
	// The real session runs about four times faster than it did, from its first edit to the dialog of the push
	stage.seek = (second) => frame.play(WORK_AT + Math.min(1, second / 3.1) * (DIALOG_AT - WORK_AT));
	return [];
}

async function shot5(stage) {
	await room(stage);
	add(stage, `<div class="stand mirror" style="left:180px;bottom:110px;height:780px">${person(stage, "talk")}</div>`);
	pop(add(stage, `<div class="soft-line" style="left:780px;top:330px;font-size:190px;color:var(--key)">"Yes."</div>`), 0.4);
	add(stage, claire("please", "right:0;bottom:-8px;height:640px"));
	const happy = add(stage, claire("happy", "right:0;bottom:-8px;height:640px"));
	animate(happy, [{ opacity: 0 }, { opacity: 1 }], 1.5, 0.25);
	const bubble = add(stage, `<div class="bubble" style="right:300px;top:150px">Tests pass. Can I push?<div class="choices"><span class="yes">Yes</span><span>No</span></div></div>`);
	const [yesX, yesY] = centre(bubble.querySelector(".yes"));
	travel(add(stage, `<div class="cursor" style="left:${yesX - 6}px;top:${yesY - 4}px"></div>`), 0.6, "380px 420px", 0.8);
	sayAnywhere(stage, 84, 0);
	caption(stage, "Answer out loud. Or just click.", 1.6);
	stage.seek = (second) => bubble.querySelector(".yes").classList.toggle("pressed", second >= 1.45);
	return [];
}

const JOBS = [
	{ name: "Translate the docs", step: "Edit(docs/fr/guide.md)", done: 72, hue: "#58f0ff" },
	{ name: "Review PR #173", step: "Bash(gh pr diff 173)", done: 40, hue: "#ff5fd2" },
	{ name: "Refactor the parser", step: "Update(src/parser.py)", done: 55, hue: "#ffcf4d" },
	{ name: "Write the tests", step: "Bash(pytest) 128 passed", done: 100, hue: "#2fb36a" },
	{ name: "Render the video", step: "Bash(ffmpeg -i film.mp4)", done: 23, hue: "#6f8bff" },
];
const job = ({ name, step, done, hue }, style, extra = "") => `<div class="job ${extra}" style="--hue:${hue};${style}">${name}<small>${step}</small><div class="bar"><i style="width:${done}%"></i></div></div>`;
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
const growBars = (card, at) => {
	const bar = card.querySelector(".bar i");
	animate(bar, [{ width: `${Math.max(4, Number.parseFloat(bar.style.width) - 30)}%` }, { width: bar.style.width }], at, 3.2, "linear");
};

async function shot6(stage) {
	neon(stage);
	enter(add(stage, claire("present", "left:-60px;bottom:-8px;height:660px")), 0, { rise: 60 });
	const places = [[760, 420, -14, -4], [1190, 360, -10, 3], [1520, 470, -6, 6], [880, 690, -12, -2], [1320, 730, -8, 4]];
	JOBS.forEach((item, index) => {
		const [left, top, turn, tilt] = places[index];
		const card = add(stage, job(item, `left:${left}px;top:${top}px;transform:perspective(1600px) rotateY(${turn}deg) rotate(${tilt}deg)`));
		const at = 0.35 + index * 0.14;
		animate(card, [{ opacity: 0, translate: `${420 - left}px ${720 - top}px`, scale: "0.3" }, { opacity: 1, translate: "0 0", scale: "1" }], at, 0.6);
		growBars(card, at);
	});
	title(stage, `Run five jobs.<br><span class="soft key" style="font-size:0.75em">Follow them anywhere.</span>`, "left:700px;top:60px;--size:136px", 0.2);
	return [];
}

function phone(stage, scene, style) {
	const handset = add(stage, `<div class="phone" style="${style}"><div class="screen">
		<div class="status"><span>9:41</span><span class="island"></span><span>5G<span class="battery"><i></i></span></span></div>
		<iframe src="/?scene=${scene}"></iframe>
	</div></div>`);
	const frame = handset.querySelector("iframe");
	const ready = new Promise((resolve) => {
		const poll = () => (frame.contentWindow?.__ready ? resolve() : setTimeout(poll, 50));
		poll();
	});
	return { handset, frame, ready };
}

async function shot7(stage) {
	neon(stage);
	const flying = [
		add(stage, job(JOBS[0], "left:180px;top:420px;transform:rotate(-8deg) scale(0.9);filter:blur(1.5px);opacity:0.85")),
		add(stage, job(JOBS[2], "left:420px;top:640px;transform:rotate(5deg) scale(0.8);filter:blur(2.5px);opacity:0.75")),
		add(stage, job(JOBS[4], "left:600px;top:300px;transform:rotate(-3deg) scale(0.75);filter:blur(1px);opacity:0.9")),
	];
	flying.forEach((card, index) => animate(card, [{ translate: "-260px 40px" }, { translate: "0 0" }, { translate: "520px -40px", opacity: 0 }], 0, 1.6 + index * 0.3, "linear"));
	const { handset, ready } = phone(stage, "list", "left:1000px;top:100px;transform:perspective(2000px) rotateY(-10deg) rotate(2deg)");
	travel(handset, 0, "900px 60px", 0.8);
	const notice = add(stage, `<div class="chip" style="left:1020px;top:150px;width:400px;border-radius:24px;padding:14px 20px;font-size:20px;line-height:1.3;transform:perspective(2000px) rotateY(-10deg) rotate(2deg)"><span style="color:var(--alarm)">●</span> Claire · Review PR #173<br><span style="font-weight:500;color:var(--muted)">Tests pass. Can I merge it?</span></div>`);
	animate(notice, [{ opacity: 0, translate: "0 -90px" }, { opacity: 1, translate: "0 0" }], 2.0, 0.45);
	title(stage, `Run five jobs.<br><span class="soft key" style="font-size:0.75em">Follow them anywhere.</span>`, "left:110px;top:80px;--size:84px", 0);
	caption(stage, "Same sessions. In your pocket.", 0.7, "left:640px");
	return [ready];
}

async function shot8(stage) {
	neon(stage);
	const { frame, ready, handset } = phone(stage, "asked", "left:745px;top:30px;transform:scale(1.13);transform-origin:50% 0");
	animate(handset, [{ scale: "0.82", translate: "120px 60px" }, { scale: "1", translate: "0 0" }], 0, 0.8);
	title(stage, `Run five jobs.<br><span class="soft key" style="font-size:0.75em">Follow them anywhere.</span>`, "left:110px;top:80px;--size:84px", 0);
	caption(stage, "Answer from the couch.", 0.9, "left:1300px;bottom:auto;top:500px;transform:none;font-size:60px");
	await ready;
	const button = [...frame.contentDocument.querySelectorAll("button")].find((candidate) => /allow|yes/i.test(candidate.textContent));
	if (button) {
		const inner = button.getBoundingClientRect();
		const outer = frame.getBoundingClientRect();
		const scale = outer.width / frame.offsetWidth;
		const x = outer.left + (inner.left + inner.width / 2) * scale;
		const y = outer.top + (inner.top + inner.height / 2) * scale;
		const halo = add(stage, `<div class="halo" style="left:${x - 46}px;top:${y - 46}px;width:92px;height:92px;background:rgba(255,210,63,0.35);border:4px solid var(--key)"></div>`);
		animate(halo, [{ opacity: 0, scale: "1.8" }, { opacity: 1, scale: "0.9", offset: 0.6 }, { opacity: 1, scale: "1" }], 1.9, 0.5);
	}
	return [];
}

const RULES = ["Commit messages in English", "Tabs, never spaces", "Ask before a force push", "Tests through the public API"];

async function shot9(stage) {
	ground(stage, { glow: [255, 175, 80], horizon: 720, glyphs: "no em-dash in docs commit in English tabs ", lightX: -3, lightZ: 5, spread: 6 });
	enter(add(stage, claire("thinking", "right:20px;bottom:-8px;height:640px")), 0, { rise: 60 });
	title(stage, `Correct her <span class="key">once.</span>`, "left:110px;top:80px;--size:118px", 0.1);
	const said = add(stage, `<div class="said" style="bottom:auto;top:300px;left:110px;right:auto;text-align:left;font-size:76px">"No em-dashes in my docs. <span class="key">Ever.</span>"</div>`);
	words(said, 0.3, { stagger: 0.16, dim: true });
	RULES.forEach((rule, index) => add(stage, `<div class="memory on-light" style="left:${130 + index * 6}px;top:${560 + index * 62}px;opacity:${1 - index * 0.18}">${rule}</div>`));
	const fresh = add(stage, `<div class="memory on-light" style="left:640px;top:500px;transform:rotate(-5deg) scale(1.12);box-shadow:0 0 60px rgba(255,210,110,0.8)">No em-dash in docs</div>`);
	animate(fresh, [{ opacity: 0, translate: "160px -190px", scale: "0.6" }, { opacity: 1, translate: "0 0", scale: "1" }], 2.0, 0.6);
	const counter = add(stage, `<div class="counter" style="left:136px;top:860px">memory · <b>41</b> rules</div>`);
	stage.seek = (second) => {
		counter.querySelector("b").textContent = second >= 2.6 ? "41" : "40";
	};
	return [];
}

// The dream: night only around Claire, the day's memories as fireflies merging into a constellation
function dream(context) {
	const [x, y] = [960, 520];
	const halo = context.createRadialGradient(x, y, 40, x, y, 760);
	halo.addColorStop(0, "rgba(40,58,150,0.98)");
	halo.addColorStop(0.55, "rgba(16,22,70,0.96)");
	halo.addColorStop(1, "rgba(8,10,30,0)");
	context.fillStyle = halo;
	context.beginPath();
	context.ellipse(x, y, 980, 640, 0, 0, Math.PI * 2);
	context.fill();
	context.save();
	context.beginPath();
	context.ellipse(x, y, 760, 470, 0, 0, Math.PI * 2);
	context.clip();
	stars(context, { count: 260, seed: 21, top: 40, bottom: 1000 });
	context.restore();
	context.fillStyle = "#f7e7a6";
	context.shadowColor = "rgba(247,231,166,0.9)";
	context.shadowBlur = 40;
	context.beginPath();
	context.arc(560, 210, 62, 0, Math.PI * 2);
	context.fill();
	context.globalCompositeOperation = "destination-out";
	context.shadowBlur = 0;
	context.beginPath();
	context.arc(590, 190, 58, 0, Math.PI * 2);
	context.fill();
	context.globalCompositeOperation = "source-over";
}

function constellation(context) {
	const points = [[1180, 250], [1290, 190], [1400, 235], [1460, 150], [1330, 330]];
	context.strokeStyle = "rgba(255,231,160,0.75)";
	context.lineWidth = 2;
	context.setLineDash([8, 7]);
	context.beginPath();
	points.forEach(([px, py], index) => (index ? context.lineTo(px, py) : context.moveTo(px, py)));
	context.stroke();
	context.setLineDash([]);
	const next = random(5);
	points.forEach(([px, py]) => {
		context.fillStyle = "#fff6d0";
		context.shadowColor = "#ffd76a";
		context.shadowBlur = 26;
		context.beginPath();
		context.arc(px, py, 5 + next() * 4, 0, Math.PI * 2);
		context.fill();
	});
	context.shadowBlur = 0;
}

async function shot10(stage) {
	ground(stage, { glow: NIGHT_BLUE, horizon: 760, lightZ: 5, spread: 6 });
	const night = canvas(stage);
	dream(night);
	animate(night.canvas, [{ opacity: 0, scale: "0.6" }, { opacity: 1, scale: "1" }], 0, 1.0);
	const sky = canvas(stage);
	constellation(sky);
	animate(sky.canvas, [{ opacity: 0 }, { opacity: 1 }], 2.6, 0.8);
	add(stage, claire("idle_blink", "left:50%;bottom:-8px;height:620px;transform:translateX(-50%);z-index:5"));
	const memories = ["Commit messages in English", "No em-dash in docs", "no em-dashes, ever", "used the blue theme once"]
		.map((text) => add(stage, `<div class="memory" style="left:0;top:0">${text}</div>`));
	animate(memories[3], [{ filter: "blur(0)" }, { filter: "blur(1.5px)" }], 2.4, 0.8);
	stage.seek = (second) => memories.forEach((memory, index) => carousel(memory, index, second));
	const line = add(stage, `<div class="soft-line" style="left:0;right:0;top:60px;text-align:center;font-size:110px;color:#fff6d8;text-shadow:0 0 40px rgba(255,215,110,0.5)">She dreams on it.</div>`);
	words(line, 0.4, { stagger: 0.12 });
	return [];
}

// The memories circle around Claire's head on a tilted ring, nearer ones larger and in front of her, after spiralling out of her
function carousel(memory, index, second) {
	const [centreX, centreY, width, depth] = [960, 470, 560, 120];
	const born = 0.5 + index * 0.25;
	const grown = Math.min(1, Math.max(0, (second - born) / 1.1));
	const eased = 1 - (1 - grown) ** 3;
	let angle = index * (Math.PI / 2) + second * ((Math.PI * 2) / 6);
	let reach = 0.3 + 0.7 * eased;
	let opacity = eased;
	// The twin of "No em-dash in docs" slides onto it along the ring and fades into it
	if (index === 2 && second > 2.6) {
		const merge = Math.min(1, (second - 2.6) / 0.9);
		angle += (Math.PI / 2 - Math.PI) * merge;
		opacity = 1 - merge;
	}
	if (index === 3) opacity = Math.min(opacity, 1 - 0.72 * Math.min(1, Math.max(0, (second - 2.4) / 0.8)));
	const front = Math.sin(angle);
	const scale = 0.85 + 0.25 * front;
	const x = centreX + Math.cos(angle) * width * reach - memory.offsetWidth / 2;
	const y = centreY + front * depth * reach - memory.offsetHeight / 2;
	memory.style.transform = `translate(${x}px, ${y}px) scale(${scale})`;
	memory.style.opacity = String(opacity);
	memory.style.zIndex = front > 0 ? "6" : "4";
}

function sunrise(context) {
	const sky = context.createLinearGradient(0, 0, 0, 720);
	sky.addColorStop(0, "rgba(40,30,80,0)");
	sky.addColorStop(0.6, "rgba(255,120,110,0.35)");
	sky.addColorStop(1, "rgba(255,190,90,0.75)");
	context.fillStyle = sky;
	context.fillRect(0, 0, W, 720);
	const sun = context.createRadialGradient(1320, 720, 20, 1320, 720, 420);
	sun.addColorStop(0, "rgba(255,240,190,1)");
	sun.addColorStop(0.25, "rgba(255,200,110,0.85)");
	sun.addColorStop(1, "rgba(255,140,80,0)");
	context.fillStyle = sun;
	context.fillRect(700, 260, 1240, 460);
}

async function shot11(stage) {
	ground(stage, { glow: [255, 170, 110], horizon: 720, lightX: 2, lightZ: 4, spread: 8, paint: sunrise });
	enter(add(stage, claire("happy", "right:120px;bottom:-8px;height:660px")), 0, { rise: 40 });
	const bubble = add(stage, `<div class="bubble" style="right:620px;top:230px">I dreamt of 2 new rules.<br>Keep them?<div class="choices"><span class="yes">Keep</span><span>Drop</span></div></div>`);
	pop(bubble, 0.25);
	const [keepX, keepY] = centre(bubble.querySelector(".yes"));
	travel(add(stage, `<div class="cursor" style="left:${keepX - 6}px;top:${keepY - 4}px"></div>`), 0.5, "420px 380px", 0.8);
	// Once kept, the two rules leave the bubble, fly into Claire's head and fade, and her head glows as they land
	const [headX, headY] = [1340, 640];
	const kept = [
		add(stage, `<div class="memory on-light" style="left:760px;top:540px">No em-dash in docs</div>`),
		add(stage, `<div class="memory on-light" style="left:800px;top:610px">Commit messages in English</div>`),
	];
	kept.forEach((memory, index) => {
		const [x, y] = centre(memory);
		animate(memory, [
			{ opacity: 0, translate: "0 -40px", scale: "0.8", easing: "cubic-bezier(0.05, 0.7, 0.1, 1)" },
			{ opacity: 1, translate: "0 0", scale: "1", offset: 0.25 },
			{ opacity: 1, translate: "0 0", scale: "1", offset: 0.45, easing: "cubic-bezier(0.3, 0, 0.8, 0.15)" },
			{ opacity: 1, translate: `${headX - x}px ${headY - y}px`, scale: "0.25", offset: 0.88 },
			{ opacity: 0, translate: `${headX - x}px ${headY - y}px`, scale: "0.1" },
		], 1.45 + index * 0.12, 1.4, "linear");
	});
	// Lights up as the second rule reaches her head, at 1.57 + 0.88 x 1.4 seconds
	const glow = add(stage, `<div class="halo" style="left:${headX - 160}px;top:${headY - 160}px;width:320px;height:320px;mix-blend-mode:screen;background:radial-gradient(closest-side, rgba(255,244,200,1), rgba(255,214,120,0.5) 45%, rgba(255,214,120,0))"></div>`);
	animate(glow, [{ opacity: 0, scale: "0.4", easing: "ease-out" }, { opacity: 1, scale: "1", offset: 0.35, easing: "ease-in" }, { opacity: 0, scale: "1.25" }], 2.8, 0.8, "linear");
	title(stage, `She <span class="key">remembers.</span><br><span class="soft" style="font-size:0.6em">everywhere</span>`, "left:110px;top:80px;--size:118px", 0.1);
	caption(stage, "Your rules, in every session.", 1.5);
	stage.seek = (second) => bubble.querySelector(".yes").classList.toggle("pressed", second >= 1.35);
	return [];
}

async function shot12(stage) {
	ground(stage, { glow: GOLD, horizon: 740, glyphs: "uv run clairechan-setup ", lightZ: 4, spread: 9 });
	travel(add(stage, claire("hello", "left:50%;bottom:-8px;height:560px;transform:translateX(-46%)")), 0.1, "0 600px", 0.7);
	title(stage, `Claire<span class="key">Chan</span>`, "left:0;right:0;top:70px;text-align:center;--size:230px", 0.2);
	const command = add(stage, `<div class="command" style="left:50%;top:360px;transform:translateX(-50%)"><span class="dollar">&gt; </span><span class="typed"></span><span class="caret"></span></div>`);
	enter(command, 0.9, { rise: 20 });
	enter(add(stage, `<div class="soft-line" style="left:0;right:0;top:470px;text-align:center;font-size:40px;color:var(--muted)">Free and open source, for Windows</div>`), 3.4, { rise: 16 });
	const typed = "uv run clairechan-setup";
	stage.seek = (second) => {
		command.querySelector(".typed").textContent = typed.slice(0, Math.max(0, Math.floor((second - 1.2) / 0.07)));
	};
	return [];
}

const SHOT_LIST = [shot1, shot2, shot3, shot4, shot5, shot6, shot7, shot8, shot9, shot10, shot11, shot12];

export async function build(stage, shot) {
	await Promise.all(FONTS.map((font) => document.fonts.load(font)));
	const waits = await SHOT_LIST[shot - 1](stage);
	return waits;
}
