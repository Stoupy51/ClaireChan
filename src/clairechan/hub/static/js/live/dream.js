// @ts-check

import { $, element } from "../dom.js";
import { t, when } from "../i18n.js";
import { isBusy, open } from "../conversations.js";
import { lasting } from "./model.js";

// A dream as a night that goes by: the moon fills as its steps pass, each reader is a line that is read, and each change
// it proposes lights a star of the constellation. Its steps are read from the calls its session made, in the order of its brief

// The steps of a dream in the order its brief gives them. It may skip `replay`, shown only once it was reached
const STAGES = ["digest", "readers", "sorting", "replay", "proposals", "report", "done"];
/** @type {[RegExp, string][]} The call that opens each step, as Claude Code, then Codex, name the dream's tools */
const CALLS = [
	[/(?:__|\.)dream_digest$/, "digest"], [/^(?:Agent|Task)$/, "readers"], [/(?:__|\.)dream_replay$/, "replay"],
	[/(?:__|\.)dream_propose$/, "proposals"], [/(?:__|\.)dream_done$/, "done"],
];
const STARS = 70;

let drawn = "";

/**
 * How far a dream is: when it reached each step, its readers and what it proposed
 * @param {import("./model.js").Session} session
 */
export function dreamOf(session) {
	/** @type {Record<string, number>} */
	const reached = {};
	/** @type {{ label: string, model: string }[]} */
	const readers = [];
	/** @type {string[]} */
	const proposals = [];
	for (const step of session.steps || []) {
		let stage = step.kind === "tool" ? CALLS.find(([call]) => call.test(step.tool))?.[1] : "";
		if (step.tool === "Write" && /rapport\.md$/.test(step.input?.file_path || "")) stage = "report";
		// The readers are all started together: whatever comes next comes once they answered
		if (!stage && reached.readers && !reached.sorting) stage = "sorting";
		if (!stage) continue;
		reached[stage] ??= step.at;
		if (stage === "readers") readers.push({ label: step.input?.description || "", model: step.input?.model || "" });
		if (stage === "proposals") proposals.push(step.input?.summary || "");
	}
	const shown = STAGES.filter((stage) => stage !== "replay" || reached.replay);
	const over = !isBusy(session.conversation);
	return { reached, readers, proposals, shown, over, current: shown.filter((stage) => reached[stage]).at(-1) || "" };
}

// The text that names a step of the dream
const named = (/** @type {string} */ stage) => `dream${stage[0].toUpperCase()}${stage.slice(1)}`;

/**
 * Where a dream is, in a line, as its card tells it
 * @param {import("./model.js").Session} session
 */
export function stageOf(session) {
	const dream = dreamOf(session);
	if (dream.over) return t(dream.reached.done ? "dreamOver" : "dreamStopped");
	if (!dream.current) return t("progressThinking");
	return `${t("dreamStage", dream.shown.indexOf(dream.current) + 1, dream.shown.length)}, ${t(named(dream.current))}`;
}

// A number between 0 and 1 that is always the same for the same place of the sky
const scattered = (/** @type {number} */ seed) => Math.abs(Math.sin(seed * 127.1) * 43758.5453) % 1;

function sky() {
	const made = element("div", "dream-sky");
	made.ariaHidden = "true";
	const stars = element("div", "dream-stars");
	for (let index = 0; index < STARS; index++) {
		const star = element("i");
		star.style.cssText = `--x: ${(scattered(index + 1) * 100).toFixed(1)}%; --y: ${(scattered(index + 101) * 100).toFixed(1)}%; `
			+ `--size: ${(1 + scattered(index + 201) * 1.8).toFixed(1)}px; --wait: ${(scattered(index + 301) * 6).toFixed(1)}s`;
		stars.append(star);
	}
	made.append(
		element("i", "dream-aurora"), element("i", "dream-aurora second"), stars, element("i", "dream-meteor"),
		element("i", "dream-hill"), element("i", "dream-hill near"), element("div", "dream-grain"),
	);
	return made;
}

/**
 * @param {import("./model.js").Session} session
 * @param {number} now In seconds since 1970
 */
export function drawDream(session, now) {
	const scene = $("live-dream");
	if (!scene.firstChild) {
		const moon = element("div", "dream-moon");
		moon.append(element("div", "dream-disc"));
		moon.firstElementChild.append(element("i", "dream-shade"));
		const side = element("div", "dream-side");
		side.append(moon, element("h2", "dream-stage"), element("p", "dream-time"), element("div", "dream-meter"), element("button", "live-action dream-open", t("liveOpen")));
		side.querySelector(".dream-meter").append(element("i"));
		const stage = element("div", "dream-scene");
		stage.append(side, element("ol", "dream-steps"));
		const content = element("div", "dream-content");
		content.append(element("div", "dream-constellation"), stage);
		scene.append(sky(), content);
	}
	const dream = dreamOf(session);
	const end = dream.over ? session.ended?.at || now : now;
	const index = dream.shown.indexOf(dream.current);
	const share = dream.over && dream.reached.done ? 1 : (index + (dream.over ? 1 : 0.5)) / dream.shown.length;

	scene.style.setProperty("--lit", String(Math.max(0, share)));
	scene.dataset.over = String(dream.over);
	scene.querySelector(".dream-stage").textContent = dream.over ? t(dream.reached.done ? "dreamOver" : "dreamStopped") : t("dreamStage", index + 1, dream.shown.length);
	scene.querySelector(".dream-time").textContent = t("dreamFor", when(session.since || now), lasting(end - (session.since || end)));
	/** @type {HTMLButtonElement} */ (scene.querySelector(".dream-open")).onclick = () => open(session.conversation);

	// The steps are built again only when the dream went further: what moves on them goes on in between
	const signature = JSON.stringify([dream.reached, dream.readers, dream.proposals.length, dream.over, session.conversation]);
	if (signature !== drawn) {
		const before = scene.querySelectorAll(".dream-star").length;
		drawn = signature;
		scene.querySelector(".dream-steps").replaceChildren(...dream.shown.map((stage) => step(stage, dream)));
		scene.querySelector(".dream-constellation").replaceChildren(...constellation(dream.proposals, before));
	}
	for (const time of /** @type {NodeListOf<HTMLElement>} */ (scene.querySelectorAll("time[data-stage]"))) {
		const at = dream.reached[time.dataset.stage];
		const next = dream.shown.slice(dream.shown.indexOf(time.dataset.stage) + 1).map((stage) => dream.reached[stage]).find(Boolean);
		time.textContent = at ? lasting((next || end) - at) : "";
	}
}

/**
 * A step of the dream, with what tells how far it is: its readers, or what it proposed
 * @param {string} stage
 * @param {ReturnType<typeof dreamOf>} dream
 */
function step(stage, dream) {
	const later = dream.shown.slice(dream.shown.indexOf(stage) + 1).some((each) => dream.reached[each]);
	const row = element("li");
	row.dataset.state = !dream.reached[stage] ? (later ? "skipped" : "next") : later || dream.over ? "done" : "now";
	const told = element("div", "dream-told");
	told.append(element("strong", "", t(named(stage))), element("p", "", t(`${named(stage)}Note`)));

	if (stage === "readers" && dream.readers.length) {
		const readers = element("div", "dream-readers");
		for (const [index, reader] of dream.readers.entries()) {
			const bar = element("span", "", t("dreamReader", index + 1));
			bar.title = [reader.label, reader.model].filter(Boolean).join(", ");
			readers.append(bar);
		}
		told.append(readers);
	}
	if (stage === "proposals" && dream.proposals.length) {
		const list = element("ol", "dream-proposals");
		list.append(...dream.proposals.map((summary) => element("li", "", summary)));
		told.append(list);
	}
	const time = element("time");
	time.dataset.stage = stage;
	row.append(element("span", "dream-mark"), told, time);
	return row;
}

/**
 * The stars the proposals light, each joined to the one before: those past the `before` first ones just appeared
 * @param {string[]} proposals
 * @param {number} before
 */
function constellation(proposals, before) {
	const places = proposals.map((_, index) => {
		const along = (index + 0.5) / Math.max(proposals.length, 6);
		return [6 + along * 88, 22 + Math.sin(index * 1.9) * 14 + scattered(index + 7) * 18];
	});
	const lines = element("div", "dream-joins");
	lines.innerHTML = `<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true"><polyline points="${places.map((place) => place.join(",")).join(" ")}"/></svg>`;
	return [lines, ...proposals.map((summary, index) => {
		const star = element("span", index >= before ? "dream-star fresh" : "dream-star", String(index + 1));
		star.title = summary;
		star.style.left = `${places[index][0]}%`;
		star.style.top = `${places[index][1]}%`;
		return star;
	})];
}
