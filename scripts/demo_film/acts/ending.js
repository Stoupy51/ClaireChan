// Act 5: the morning, where keeping what she dreamt sends it into her head, then she comes down to the end card
import { animate, centre, pop, travel } from "../motion.js";
import { H, W } from "../space.js";
import { GOLD, actor, add, caption, easeInOut, ground, leave, lerp, show, span, title } from "../stage.js";
import { RULES } from "./dream.js";

export const cues = [
	[0.0, "bright"], [0.25, "pop"], [1.35, "click"], [1.4, "done"], [1.6, "swish"], [2.75, "land"], [2.95, "land"], [4.3, "whoosh"],
	[5.0, "wake"], ...Array.from({ length: 12 }, (_, index) => [6.0 + index * 0.12, "type"]), [8.0, "chord"],
];

// Where the dream leaves her: the middle of her picture and its height
const DREAMT = [960, 640];

function sunrise(context) {
	const sky = context.createLinearGradient(0, 0, 0, 720);
	sky.addColorStop(0, "rgba(40,30,80,0)");
	sky.addColorStop(0.6, "rgba(255,120,110,0.35)");
	sky.addColorStop(1, "rgba(255,190,90,0.75)");
	context.fillStyle = sky;
	context.fillRect(0, 0, W, 720);
	const sun = context.createRadialGradient(960, 720, 20, 960, 720, 420);
	sun.addColorStop(0, "rgba(255,240,190,1)");
	sun.addColorStop(0.25, "rgba(255,200,110,0.85)");
	sun.addColorStop(1, "rgba(255,140,80,0)");
	context.fillStyle = sun;
	context.fillRect(340, 260, 1240, 460);
}

export async function ending(stage) {
	const morning = ground(stage, { glow: [255, 170, 110], horizon: 720, lightX: 0, lightZ: 4, spread: 8, paint: sunrise });
	const card = ground(stage, { glow: GOLD, horizon: 740, glyphs: "uv run clairechan-setup ", lightZ: 4, spread: 9 });
	const claire = actor(stage, ["happy", "hello"], "z-index:2");
	const bubble = add(stage, `<div class="bubble" style="right:720px;top:300px;z-index:3">I dreamt of 2 new rules.<br>Keep them?<div class="choices"><span class="yes">Keep</span><span>Drop</span></div></div>`);
	pop(bubble, 0.25);
	leave(bubble, 4.1);
	const [keepX, keepY] = centre(bubble.querySelector(".yes"));
	const cursor = add(stage, `<div class="cursor" style="left:${keepX - 6}px;top:${keepY - 4}px;z-index:4"></div>`);
	travel(cursor, 0.5, "420px 380px", 0.8);
	animate(cursor, [{ opacity: 0 }, { opacity: 1 }], 0.45, 0.2);
	leave(cursor, 2.0);

	// Once kept, the two rules leave the bubble, fly into Claire's head and fade, and her head glows as they land
	const [headX, headY] = [DREAMT[0], 660];
	const kept = [
		add(stage, `<div class="memory" style="left:520px;top:590px;z-index:3">${RULES[0]}</div>`),
		add(stage, `<div class="memory" style="left:1140px;top:590px;z-index:3">No em-dash in docs</div>`),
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
	const halo = add(stage, `<div class="halo" style="left:${headX - 160}px;top:${headY - 160}px;width:320px;height:320px;z-index:3;mix-blend-mode:screen;background:radial-gradient(closest-side, rgba(255,244,200,1), rgba(255,214,120,0.5) 45%, rgba(255,214,120,0))"></div>`);
	animate(halo, [{ opacity: 0, scale: "0.4", easing: "ease-out" }, { opacity: 1, scale: "1", offset: 0.35, easing: "ease-in" }, { opacity: 0, scale: "1.25" }], 2.8, 0.8, "linear");

	leave(title(stage, `She <span class="key">remembers.</span><br><span class="soft" style="font-size:0.6em">everywhere</span>`, "left:110px;top:80px;--size:118px", 0.1), 4.1);
	leave(caption(stage, "Your rules, in every session.", 1.5, "left:110px;transform:none"), 4.1);

	// The end card comes down around her
	title(stage, `Claire<span class="key">Chan</span>`, "left:0;right:0;top:70px;text-align:center;--size:230px", 5.0);
	const command = add(stage, `<div class="command" style="left:50%;top:360px;transform:translateX(-50%)"><span class="dollar">&gt; </span><span class="typed"></span><span class="caret"></span></div>`);
	animate(command, [{ opacity: 0, translate: "0 20px" }, { opacity: 1, translate: "0 0" }], 5.6);
	const open = add(stage, `<div class="soft-line" style="left:0;right:0;top:470px;text-align:center;font-size:40px;color:var(--muted)">Free and open source, for Windows</div>`);
	animate(open, [{ opacity: 0, translate: "0 16px" }, { opacity: 1, translate: "0 0" }], 8.0);
	const typed = "uv run clairechan-setup";

	stage.seek = (second) => {
		const settled = easeInOut(span(second, 4.2, 5.4));
		for (const layer of morning) show(layer, 1 - span(second, 4.4, 5.8));
		for (const layer of card) show(layer, span(second, 4.4, 5.8));
		bubble.querySelector(".yes").classList.toggle("pressed", second >= 1.35);
		// Fast, or her raised hand shows as a ghost
		const waving = span(second, 5.0, 5.08);
		claire.place(lerp(DREAMT[0], 982, settled), lerp(DREAMT[1], 560, settled), { happy: 1 - waving, hello: waving }, { drop: Math.sin(second * 1.7) * 3 });
		command.querySelector(".typed").textContent = typed.slice(0, Math.max(0, Math.floor((second - 6.0) / 0.06)));
	};
	return [];
}

