// @ts-check

import { $ } from "../dom.js";
import { above, branch, idea, kids, map } from "./model.js";
import { board, center, fit, render } from "./view.js";
import { leaveMode, select } from "./selection.js";
import { closeOutline } from "./outline.js";

// The map alone on the screen: in focus, edited without its bars, or presented, one branch after another as slides

const LARGEST = 2;

/** @type {string[]} */
let slides = [];
let at = 0;

export function wirePresent() {
	$("map-slide-next").onclick = () => turn(1);
	$("map-slide-previous").onclick = () => turn(-1);
	$("map-slide-end").onclick = endPresentation;
	$("map-unfocus").onclick = toggleFocus;
	document.addEventListener("fullscreenchange", () => {
		if (document.fullscreenElement) return;
		if (board.slide) endPresentation();
		else if (document.body.classList.contains("map-focus")) toggleFocus();
	});
	addEventListener("resize", () => { if (board.slide) frame(); });
}

export function toggleFocus() {
	document.body.classList.toggle("map-focus");
	$("map-style").hidden = true;
}

// Every idea that has children makes a slide, the selected idea's branch alone when one is selected: first the whole of it,
// then each branch with what it holds, depth first
export function present() {
	const start = board.selected && kids(board.selected).length ? board.selected : map.root;
	closeOutline();
	leaveMode();
	select("");
	slides = branch(start).filter((id) => id === start || kids(id).length);
	at = 0;
	document.body.classList.add("map-presenting");
	$("map-slides").hidden = false;
	$("maps").requestFullscreen?.().catch(() => {});
	turn(0);
}

/** @param {number} step */
function turn(step) {
	at = Math.min(slides.length - 1, Math.max(0, at + step));
	const id = slides[at];
	board.slide = new Set(at ? [id, ...kids(id)] : branch(id));
	// What is folded on the way to the slide opens for it, the map itself staying as it is
	map.opened = new Set(at ? [...above(id), id] : above(id));
	render();
	frame();
	$("map-slide-count").textContent = `${at + 1} / ${slides.length}`;
	$("map-slide-title").textContent = idea(id).title.split("\n")[0];
	$("map-slide-previous").toggleAttribute("disabled", !at);
	$("map-slide-next").toggleAttribute("disabled", at === slides.length - 1);
}

function frame() {
	fit([...board.slide], LARGEST);
}

// A presentation ends when another device deletes an idea it shows
export function checkSlides() {
	if (!slides.every(idea)) endPresentation();
}

export function endPresentation() {
	if (!board.slide) return;
	const id = slides[at];
	board.slide = null;
	map.opened = new Set();
	document.body.classList.remove("map-presenting");
	$("map-slides").hidden = true;
	if (document.fullscreenElement) document.exitFullscreen();
	render();
	if (board.places.has(id)) center(id);
}

/** @param {KeyboardEvent} event */
export function onSlideKey(event) {
	const step = { ArrowRight: 1, ArrowDown: 1, PageDown: 1, " ": 1, Enter: 1, ArrowLeft: -1, ArrowUp: -1, PageUp: -1, Backspace: -1 }[event.key];
	if (!step && event.key !== "Escape") return;
	event.preventDefault();
	if (step) turn(step);
	else endPresentation();
}

