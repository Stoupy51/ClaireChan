// @ts-check

import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { above, branch, commit, depth, editAll, idea, isFloating, kids, map, newId, redo, shown, siblings, undo } from "./model.js";
import { board, center, fit, onSheet, render, zoom } from "./view.js";
import { leaveMode, mode, pickAll, select, tops } from "./selection.js";
import { editDetails } from "./details.js";
import { pasteStyle } from "./clipboard.js";
import { goInOutline, outlined, rowOf, toggleOutline } from "./outline.js";
import { onSlideKey, toggleFocus } from "./present.js";
import { cycleTask } from "./tools.js";

// What the user does to the ideas with the keys of MindMeister, the editing of a title, and the search

const STATUS_MS = 4000;

let editing = "";

export function status(text) {
	const line = $("map-status");
	line.textContent = text;
	line.hidden = false;
	clearTimeout(Number(line.dataset.timer));
	line.dataset.timer = String(setTimeout(() => { line.hidden = true; }, STATUS_MS));
}

// Editing

export const isEditing = () => Boolean(editing);

/** @param {string} id @param {"title" | "details"} what */
export function editIdea(id, what) {
	if (map.past) return;
	if (what === "details") editDetails(id);
	else editTitle(id, null, false);
}

function editTitle(id, typed, fresh) {
	select(id);
	const node = board.nodes.get(id);
	const editor = element("textarea", "idea-editor");
	editor.value = typed ?? idea(id).title;
	editor.rows = 1;
	editing = id;
	const row = rowOf(id);
	if (row) row.replaceWith(editor);
	else {
		editor.style.transform = node.style.transform;
		editor.style.minWidth = `${Math.max(board.sizes.get(id).w, 120)}px`;
		if (idea(id).width) editor.style.maxWidth = `${idea(id).width}px`;
		editor.dataset.shape = node.dataset.shape;
		$("ideas").append(editor);
	}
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
		if (keep && idea(id) && text !== idea(id).title) commit([{ op: "edit", id, title: text }]);
		else render();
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
			if (idea(id)) addChild(id);
		} else if ((event.ctrlKey || event.metaKey) && ["b", "i"].includes(event.key.toLowerCase())) {
			event.preventDefault();
			const mark = event.key.toLowerCase() === "b" ? "**" : "*";
			const [start, end] = [editor.selectionStart, editor.selectionEnd];
			editor.setRangeText(`${mark}${editor.value.slice(start, end)}${mark}`, start, end, "select");
		}
	};
}

// A new idea without a title yet, which the user types at once
/** @param {import("./model.js").Idea} fields @param {number} [index] */
function addIdea(fields, index = -1) {
	const id = newId();
	/** @type {import("./model.js").Change[]} */
	const changes = [{ op: "add", idea: { id, title: "", ...fields }, index }];
	if (idea(fields.parent).collapsed) changes.unshift({ op: "edit", id: fields.parent, collapsed: false });
	commit(changes);
	editTitle(id, "", true);
}

export function addChild(parent = board.selected || map.root) {
	addIdea({ parent });
}

export function addSibling(after) {
	const near = board.selected;
	if (!near || near === map.root) return addChild();
	const { parent, side, at } = idea(near);
	if (isFloating(near)) return addFloating([at[0], at[1] + (after ? 60 : -60)]);
	addIdea({ parent, side }, siblings(parent).indexOf(near) + (after ? 1 : 0));
}

// A new idea tied to no other, its middle at a point of the sheet, the middle of the screen unless told
/** @param {number[]} [at] */
export function addFloating(at) {
	if (map.past) return;
	const { left, top, width, height } = $("board").getBoundingClientRect();
	const [x, y] = at || onSheet(left + width / 2, top + height / 2);
	addIdea({ parent: map.root, at: [Math.round(x), Math.round(y)] });
}

export function remove() {
	if (board.link) return removeLink();
	const ids = tops();
	if (!ids.length) return;
	const list = siblings(idea(ids[0]).parent).filter((id) => id === ids[0] || !ids.includes(id));
	const next = list[list.indexOf(ids[0]) + 1] || list[list.indexOf(ids[0]) - 1] || idea(ids[0]).parent;
	commit(ids.map((id) => ({ op: "remove", id })));
	select(next);
}

export function removeLink() {
	const { from, index } = board.link;
	board.link = null;
	editAll([from], { links: idea(from).links.filter((_link, place) => place !== index) });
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
	if (outlined()) return goInOutline(key);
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

export function fold() {
	const ids = [...board.picked].filter((id) => id !== map.root && kids(id).length);
	if (ids.length) editAll(ids, { collapsed: !idea(ids.at(-1)).collapsed });
}

// Alt+1 shows the branches of the root only, Alt+2 one level more, Alt+0 everything
function showLevels(levels) {
	commit([...map.ideas.values()]
		.filter((each) => each.parent && kids(each.id).length && Boolean(each.collapsed) !== (levels > 0 && depth(each.id) >= levels))
		.map((each) => ({ op: "edit", id: each.id, collapsed: !each.collapsed })));
}

export function toggleFullscreen() {
	if (document.fullscreenElement) document.exitFullscreen();
	else $("maps").requestFullscreen();
}

const KEYS = {
	"Tab": () => addChild(),
	"Insert": () => addChild(),
	"Enter": () => addSibling(true),
	"Shift+Enter": () => addSibling(false),
	"Ctrl+Enter": cycleTask,
	"Delete": remove,
	"Backspace": remove,
	"F2": () => board.selected && editTitle(board.selected, null, false),
	" ": fold,
	"ArrowUp": () => go("ArrowUp"),
	"ArrowDown": () => go("ArrowDown"),
	"ArrowLeft": () => go("ArrowLeft"),
	"ArrowRight": () => go("ArrowRight"),
	"Ctrl+ArrowUp": () => shift(-1),
	"Ctrl+ArrowDown": () => shift(1),
	"Ctrl+z": undo,
	"Ctrl+y": redo,
	"Ctrl+Shift+z": redo,
	"Ctrl+Shift+v": pasteStyle,
	"Ctrl+f": () => $("map-search").focus(),
	"Ctrl+a": () => pickAll(branch(map.root).filter((id) => board.places.has(id))),
	"Escape": () => (mode.kind ? leaveMode() : select("")),
	"Alt+1": () => showLevels(1),
	"Alt+2": () => showLevels(2),
	"Alt+0": () => showLevels(0),
	"F6": () => center(board.selected || map.root),
	"Ctrl+0": () => fit(),
	"Ctrl+Alt+f": toggleFullscreen,
	"Ctrl+Shift+f": toggleFocus,
	"Ctrl+Shift+o": () => toggleOutline("ideas"),
	"Ctrl+F2": () => board.selected && editDetails(board.selected),
	"+": () => zoom(1.2),
	"-": () => zoom(1 / 1.2),
};

/** @param {KeyboardEvent} event */
export function onKey(event) {
	if (editing || !map.id || $("maps").hidden || event.isComposing) return;
	const target = /** @type {HTMLElement} */ (event.target);
	if (target.closest("input, textarea, select, dialog")) return;
	if (board.slide) return onSlideKey(event);
	if (map.past) return;
	// In a menu or a panel these keys press the focused button; the toolbar's keep the focus of their last click, which is no reason to
	if (target.closest("[popover], #map-style") && ["Enter", " ", "Tab"].includes(event.key)) return;
	const typed = event.key.length === 1;
	const command = event.ctrlKey || event.metaKey;
	// Shift alone with a character only gives another character
	const shift = event.shiftKey && (command || !typed);
	const name = `${command ? "Ctrl+" : ""}${event.altKey ? "Alt+" : ""}${shift ? "Shift+" : ""}${typed ? event.key.toLowerCase() : event.key}`;
	if (KEYS[name]) {
		event.preventDefault();
		KEYS[name]();
	} else if (typed && !command && !event.altKey && board.selected) {
		event.preventDefault();
		editTitle(board.selected, event.key, false);
	}
}

// Search

let found = [];
let foundAt = -1;

export function wireSearch() {
	/** @type {HTMLInputElement} */
	const input = $("map-search");
	const plain = (text) => text.normalize("NFD").replace(/\p{M}/gu, "").toLowerCase();
	const words = ({ title, note = "", icons = "", comments = [], files = [] }) => [title, note, icons, ...comments.map(({ text }) => text), ...files.map(({ name }) => name)].join(" ");
	input.oninput = () => {
		const wanted = plain(input.value.trim());
		found = wanted ? branch(map.root).filter((id) => plain(words(/** @type {any} */ (idea(id)))).includes(wanted)) : [];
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
		const hidden = above(id).filter((each) => idea(each).collapsed);
		if (hidden.length) editAll(hidden, { collapsed: false });
		select(id);
		center(id);
	};
}

