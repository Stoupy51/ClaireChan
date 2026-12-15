// @ts-check

import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { shrink } from "../attachments.js";
import { rich } from "../markdown.js";
import { board, center, cssColor, fit, placeTools, render, reveal, zoom } from "./view.js";
import { branch, commit, depth, idea, kids, map, newId, redo, shown, siblings, undo } from "./model.js";

// What the user does to the ideas: the keys and gestures of MindMeister, the toolbar of the selected idea,
// its style, its note and its picture, and the search

const COLORS = ["", "blue", "purple", "pink", "red", "orange", "yellow", "lime", "green", "teal", "sky", "white", "gray", "dark"];
const SHAPES = ["", "plain", "line", "rect", "rounded", "pill"];
const STATUS_MS = 4000;

/** @type {{ text: string, ideas: import("./model.js").Idea[] } | null} */
let clip = null;
let editing = "";

export function select(id) {
	board.selected = id;
	for (const [each, node] of board.nodes) node.classList.toggle("selected", each === id);
	$("map-style").hidden = true;
	updateTools();
	if (id) reveal(id);
	placeTools();
}

export function status(text) {
	const line = $("map-status");
	line.textContent = text;
	line.hidden = false;
	clearTimeout(Number(line.dataset.timer));
	line.dataset.timer = String(setTimeout(() => { line.hidden = true; }, STATUS_MS));
}

function updateTools() {
	const id = board.selected;
	for (const button of /** @type {NodeListOf<HTMLButtonElement>} */ ($("map-tools").querySelectorAll("button[data-act]"))) {
		const act = button.dataset.act;
		button.disabled = act !== "child" && (!id || (act !== "edit" && act !== "style" && act !== "image" && act !== "note" && id === map.root));
	}
	$("map-fold").hidden = !id || !kids(id).length || id === map.root;
	$("map-unimage").hidden = !id || !idea(id)?.image;
}

// Editing

export function editIdea(id, field) {
	if (map.past) return;
	if (field === "note") editNote(id);
	else editTitle(id, null, false);
}

function editTitle(id, typed, fresh) {
	select(id);
	const node = board.nodes.get(id);
	const editor = element("textarea", "idea-editor");
	editor.value = typed ?? idea(id).title;
	editor.rows = 1;
	editor.style.transform = node.style.transform;
	editor.style.minWidth = `${Math.max(board.sizes.get(id).w, 120)}px`;
	if (idea(id).width) editor.style.maxWidth = `${idea(id).width}px`;
	editor.dataset.shape = node.dataset.shape;
	editing = id;
	$("ideas").append(editor);
	editor.focus();
	if (typed === null) editor.select();
	let done = false;
	const finish = (keep) => {
		if (done) return;
		done = true;
		editing = "";
		editor.remove();
		const text = editor.value.replace(/\s+$/, "");
		if (fresh && !text) {
			undo();
			map.redo.pop();
			return;
		}
		if (keep && text !== idea(id).title) commit([{ op: "edit", id, title: text }]);
		$("board").focus();
	};
	editor.onblur = () => finish(true);
	editor.onkeydown = (event) => {
		event.stopPropagation();
		if (event.isComposing) return;
		if (event.key === "Enter" && !event.shiftKey) {
			event.preventDefault();
			finish(true);
		} else if (event.key === "Escape") finish(false);
		else if (event.key === "Tab") {
			event.preventDefault();
			finish(true);
			addChild(id);
		} else if ((event.ctrlKey || event.metaKey) && ["b", "i"].includes(event.key.toLowerCase())) {
			event.preventDefault();
			const mark = event.key.toLowerCase() === "b" ? "**" : "*";
			const [start, end] = [editor.selectionStart, editor.selectionEnd];
			editor.setRangeText(`${mark}${editor.value.slice(start, end)}${mark}`, start, end, "select");
		}
	};
}

function addChild(parent = board.selected || map.root) {
	const id = newId();
	/** @type {import("./model.js").Change[]} */
	const changes = [{ op: "add", idea: { id, parent, title: "" } }];
	if (idea(parent).collapsed) changes.unshift({ op: "edit", id: parent, collapsed: false });
	commit(changes);
	editTitle(id, "", true);
}

function addSibling(after) {
	const near = board.selected;
	if (!near || near === map.root) return addChild();
	const parent = idea(near).parent;
	const id = newId();
	commit([{ op: "add", idea: { id, parent, title: "", side: idea(near).side }, index: siblings(parent).indexOf(near) + (after ? 1 : 0) }]);
	editTitle(id, "", true);
}

function remove() {
	const id = board.selected;
	if (!id || id === map.root) return;
	const list = siblings(idea(id).parent);
	const next = list[list.indexOf(id) + 1] || list[list.indexOf(id) - 1] || idea(id).parent;
	commit([{ op: "remove", id }]);
	select(next);
}

function shift(step) {
	const id = board.selected;
	if (!id || id === map.root) return;
	const index = siblings(idea(id).parent).indexOf(id) + step;
	if (index < 0 || index >= siblings(idea(id).parent).length) return;
	commit([{ op: "move", id, parent: idea(id).parent, index }]);
}

// The arrows go where the map shows: toward the root or away from it, whichever side the idea is on
function go(key) {
	const id = board.selected || map.root;
	const side = board.places.get(id)?.side || 0;
	const outward = (key === "ArrowRight" && side >= 0) || (key === "ArrowLeft" && side <= 0);
	if (key === "ArrowUp" || key === "ArrowDown") {
		const list = id === map.root ? [] : shown(idea(id).parent).filter((each) => board.places.get(each)?.side === side);
		const next = list[list.indexOf(id) + (key === "ArrowUp" ? -1 : 1)];
		if (next) select(next);
	} else if (outward) {
		const wanted = key === "ArrowRight" ? 1 : -1;
		const next = shown(id).find((child) => board.places.get(child)?.side === wanted);
		if (next) select(next);
	} else if (idea(id).parent) select(idea(id).parent);
}

// Alt+1 shows the branches of the root only, Alt+2 one level more, Alt+0 everything
function showLevels(levels) {
	commit([...map.ideas.values()]
		.filter((each) => each.parent && kids(each.id).length && Boolean(each.collapsed) !== (levels > 0 && depth(each.id) >= levels))
		.map((each) => ({ op: "edit", id: each.id, collapsed: !each.collapsed })));
}

const KEYS = {
	"Tab": () => addChild(),
	"Insert": () => addChild(),
	"Enter": () => addSibling(true),
	"Shift+Enter": () => addSibling(false),
	"Delete": remove,
	"Backspace": remove,
	"F2": () => board.selected && editTitle(board.selected, null, false),
	" ": () => board.selected && board.selected !== map.root && kids(board.selected).length && commit([{ op: "edit", id: board.selected, collapsed: !idea(board.selected).collapsed }]),
	"ArrowUp": () => go("ArrowUp"),
	"ArrowDown": () => go("ArrowDown"),
	"ArrowLeft": () => go("ArrowLeft"),
	"ArrowRight": () => go("ArrowRight"),
	"Ctrl+ArrowUp": () => shift(-1),
	"Ctrl+ArrowDown": () => shift(1),
	"Ctrl+z": undo,
	"Ctrl+y": redo,
	"Ctrl+Shift+z": redo,
	"Ctrl+f": () => $("map-search").focus(),
	"Ctrl+a": () => select(map.root),
	"Escape": () => select(""),
	"Alt+1": () => showLevels(1),
	"Alt+2": () => showLevels(2),
	"Alt+0": () => showLevels(0),
	"F6": () => center(board.selected || map.root),
	"Ctrl+0": fit,
	"Ctrl+Alt+f": () => document.fullscreenElement ? document.exitFullscreen() : $("maps").requestFullscreen(),
	"Ctrl+F2": () => board.selected && editNote(board.selected),
	"+": () => zoom(1.2),
	"-": () => zoom(1 / 1.2),
};

/** @param {KeyboardEvent} event */
export function onKey(event) {
	if (editing || !map.id || map.past || $("maps").hidden || event.isComposing) return;
	const target = /** @type {HTMLElement} */ (event.target);
	if (target.closest("input, textarea, select, dialog")) return;
	const letter = event.key.length === 1 ? event.key.toLowerCase() : event.key;
	const name = `${event.ctrlKey || event.metaKey ? "Ctrl+" : ""}${event.altKey ? "Alt+" : ""}${event.shiftKey && event.key.length > 1 ? "Shift+" : ""}${letter}`;
	const name2 = event.shiftKey && event.key.length === 1 && (event.ctrlKey || event.metaKey) ? name.replace("Ctrl+", "Ctrl+Shift+") : name;
	if (KEYS[name2]) {
		event.preventDefault();
		KEYS[name2]();
	} else if (event.key.length === 1 && !event.ctrlKey && !event.metaKey && !event.altKey && board.selected) {
		event.preventDefault();
		editTitle(board.selected, event.key, false);
	}
}

// Copy, cut and paste: a branch goes out as an indented outline; what comes in is a picture for the selected idea,
// the branch this page copied, or lines of text that become ideas, nested by their indentation

/** @param {ClipboardEvent} event */
export function onClipboard(event) {
	if (editing || !map.id || $("maps").hidden || /** @type {HTMLElement} */ (event.target).closest("input, textarea, dialog")) return;
	if (event.type === "paste") return paste(event);
	const id = board.selected;
	if (!id) return;
	event.preventDefault();
	const ideas = branch(id).map(idea);
	const text = ideas.map((each) => `${"\t".repeat(depth(each.id) - depth(id))}${each.title.replace(/\n/g, " ")}`).join("\n");
	clip = { text, ideas };
	event.clipboardData.setData("text/plain", text);
	if (event.type === "cut") remove();
}

/** @param {ClipboardEvent} event */
function paste(event) {
	const parent = board.selected || map.root;
	const image = [...event.clipboardData.files].find((file) => file.type.startsWith("image/"));
	event.preventDefault();
	if (image) {
		setImage(parent, image);
		return;
	}
	const text = event.clipboardData.getData("text/plain").replace(/\r/g, "");
	const copied = clip?.text === text ? clip.ideas : outlineIdeas(text);
	if (!copied.length) return;
	// The ideas whose parent is not pasted with them go under the selected idea
	const fresh = new Map(copied.map((each) => /** @type {[string, string]} */ ([each.id, newId()])));
	commit(copied.map((each) => ({
		op: /** @type {const} */ ("add"),
		idea: { ...each, id: fresh.get(each.id), parent: fresh.get(each.parent) ?? parent, side: fresh.has(each.parent) ? each.side : "" },
	})));
	select(fresh.get(copied[0].id));
}

// Lines of text as ideas, each under the last line less indented than itself, a list marker taken off
function outlineIdeas(text) {
	const open = [{ indent: -1, id: "" }];
	const ideas = [];
	for (const line of text.split("\n").filter((each) => each.trim())) {
		const indent = line.match(/^\s*/)[0].replace(/\t/g, "  ").length;
		while (open.at(-1).indent >= indent) open.pop();
		const id = newId();
		ideas.push({ id, parent: open.at(-1).id, title: line.trim().replace(/^[-*+]\s+/, "") });
		open.push({ indent, id });
	}
	return ideas;
}

async function setImage(id, file) {
	try {
		const picture = await shrink(file);
		const answer = await api("/api/map-images", {
			method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ type: picture.type, data: picture.data }),
		});
		commit([{ op: "edit", id, image: (await answer.json()).name }]);
	} catch (error) {
		status(t("mapImageFailed", reason(error)));
	}
}

// Note

function editNote(id) {
	select(id);
	/** @type {HTMLDialogElement} */
	const dialog = $("map-note");
	/** @type {HTMLTextAreaElement} */
	const text = $("map-note-text");
	text.value = idea(id).note || "";
	const preview = () => {
		$("map-note-preview").replaceChildren();
		rich($("map-note-preview"), text.value);
	};
	text.oninput = preview;
	preview();
	$("map-note-title").textContent = idea(id).title.split("\n")[0];
	dialog.onclose = () => {
		if (dialog.returnValue === "save" && map.ideas.has(id) && text.value.trim() !== (idea(id).note || "")) commit([{ op: "edit", id, note: text.value.trim() }]);
	};
	dialog.returnValue = "";
	dialog.showModal();
}

// Toolbar and style

export function wireTools() {
	$("map-tools").addEventListener("click", (event) => {
		const button = /** @type {HTMLElement} */ (event.target).closest("button[data-act]");
		if (!(button instanceof HTMLButtonElement)) return;
		const id = board.selected;
		const acts = {
			child: () => addChild(),
			sibling: () => addSibling(true),
			edit: () => editTitle(id, null, false),
			style: () => toggleStyle(),
			image: () => $("map-file").click(),
			unimage: () => commit([{ op: "edit", id, image: "" }]),
			note: () => editNote(id),
			fold: () => commit([{ op: "edit", id, collapsed: !idea(id).collapsed }]),
			remove,
		};
		acts[button.dataset.act]();
	});
	/** @type {HTMLInputElement} */
	const file = $("map-file");
	file.onchange = () => {
		if (file.files[0] && board.selected) setImage(board.selected, file.files[0]);
		file.value = "";
	};
	const style = $("map-style");
	const colors = element("div", "swatches");
	for (const color of COLORS) {
		const swatch = element("button", `swatch-color${color ? "" : " auto"}`);
		swatch.type = "button";
		swatch.title = color ? color : t("mapAutomatic");
		swatch.style.setProperty("--c", color ? cssColor(color) : "transparent");
		swatch.onclick = () => commit([{ op: "edit", id: board.selected, color }]);
		colors.append(swatch);
	}
	/** @type {HTMLInputElement} */
	const custom = element("input", "custom-color");
	custom.type = "color";
	custom.title = t("mapCustomColor");
	custom.onchange = () => commit([{ op: "edit", id: board.selected, color: custom.value }]);
	colors.append(custom);
	const shapes = element("div", "shapes");
	for (const shape of SHAPES) {
		const button = element("button", "shape", t(`mapShape_${shape || "auto"}`));
		button.type = "button";
		button.dataset.shape = shape;
		button.onclick = () => commit([{ op: "edit", id: board.selected, shape }]);
		shapes.append(button);
	}
	style.append(element("h4", "", t("mapColor")), colors, element("h4", "", t("mapShape")), shapes);
}

function toggleStyle() {
	$("map-style").hidden = !$("map-style").hidden;
	placeTools();
}

// Search

let found = [];
let foundAt = -1;

export function wireSearch() {
	/** @type {HTMLInputElement} */
	const input = $("map-search");
	const fold = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
	input.oninput = () => {
		const wanted = fold(input.value.trim());
		found = wanted ? [...map.ideas.values()].filter((each) => fold(`${each.title} ${each.note || ""}`).includes(wanted)).map((each) => each.id) : [];
		foundAt = -1;
		board.found = new Set(found);
		$("map-found").textContent = wanted ? t("mapFound", found.length) : "";
		render();
	};
	input.onkeydown = (event) => {
		if (event.key === "Escape") {
			input.value = "";
			input.dispatchEvent(new Event("input"));
			input.blur();
		}
		if (event.key !== "Enter" || !found.length) return;
		foundAt = (foundAt + (event.shiftKey ? -1 : 1) + found.length) % found.length;
		const id = found[foundAt];
		const hidden = branchAbove(id).filter((above) => idea(above).collapsed);
		if (hidden.length) commit(hidden.map((above) => ({ op: "edit", id: above, collapsed: false })));
		select(id);
		center(id);
	};
}

function branchAbove(id) {
	const above = [];
	for (let parent = idea(id).parent; parent; parent = idea(parent).parent) above.push(parent);
	return above;
}

