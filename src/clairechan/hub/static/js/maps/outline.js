// @ts-check

import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { above, branch, depth, editAll, idea, kids, map, shown } from "./model.js";
import { board, content, placeTools, reveal, tint } from "./view.js";
import { editIdea, isEditing } from "./edit.js";
import { mode, pick, pressed, select } from "./selection.js";

// The open map as an indented list, or its tasks alone, the next due first. It covers the board, which stays laid out under it,
// and the keys, the toolbar and the editing of a title work on its rows as they do on the ideas

/** @type {"ideas" | "tasks"} */
let listing = "ideas";

export const outlined = () => !$("map-outline").hidden;

/** @param {string} id @returns {HTMLElement | null} The text of an idea's row, which its editor takes the place of. */
export const rowOf = (id) => (outlined() ? $("map-rows").querySelector(`[data-id="${CSS.escape(id)}"] .idea-text`) : null);

/** @param {"ideas" | "tasks"} what */
export function toggleOutline(what) {
	if (outlined() && listing === what) return closeOutline();
	$("map-outline").hidden = false;
	listing = what;
	renderOutline();
	placeTools();
}

export function closeOutline() {
	$("map-outline").hidden = true;
	placeTools();
	if (board.selected) reveal(board.selected);
}

export function wireOutline() {
	for (const button of /** @type {NodeListOf<HTMLElement>} */ ($("map-outline").querySelectorAll("[data-listing]"))) {
		button.onclick = () => {
			listing = /** @type {typeof listing} */ (button.dataset.listing);
			renderOutline();
		};
	}
	$("map-outline-close").onclick = closeOutline;
	$("map-rows").onclick = (event) => {
		const target = /** @type {HTMLElement} */ (event.target);
		const row = /** @type {HTMLElement} */ (target.closest(".map-row"));
		if (!row || target.closest("button, a, textarea")) return;
		const { id } = row.dataset;
		if (pressed(id)) return;
		if (event.shiftKey || event.ctrlKey || event.metaKey || mode.kind === "several") pick(id);
		else if (id === board.selected && board.picked.size === 1) editIdea(id, "title");
		else select(id);
	};
}

export function renderOutline() {
	// The row being edited holds the editor: it is drawn again once the title is kept
	if (!outlined() || isEditing() || !map.root) return;
	const ids = listing === "tasks" ? tasks() : visible(map.root);
	$("map-rows").replaceChildren(...ids.map(row));
	$("map-rows-empty").hidden = Boolean(ids.length);
	for (const button of /** @type {NodeListOf<HTMLElement>} */ ($("map-outline").querySelectorAll("[data-listing]"))) {
		button.ariaPressed = String(button.dataset.listing === listing);
	}
	markRow();
}

const visible = (/** @type {string} */ id) => [id, ...shown(id).flatMap(visible)];

// Those to do before those done, the next due first and those without a date last
function tasks() {
	const rank = (/** @type {string} */ id) => `${idea(id).task === "done" ? 1 : 0}${idea(id).due || "9999"}`;
	return branch(map.root).filter((id) => idea(id).task).sort((a, b) => rank(a).localeCompare(rank(b)));
}

/** @param {string} id */
function row(id) {
	const line = element("div", "map-row");
	line.dataset.id = id;
	line.dataset.task = idea(id).task || "";
	tint(line, id);
	if (listing === "tasks") {
		const path = above(id).slice(0, -1).reverse().map((each) => idea(each).title.split("\n")[0]).join(" / ");
		line.append(...content(id));
		if (path) line.append(element("span", "map-row-path", path));
		return line;
	}
	line.style.setProperty("--depth", String(depth(id)));
	const folds = kids(id).length && id !== map.root;
	const bullet = element("button", folds ? "map-bullet folds" : "map-bullet");
	bullet.type = "button";
	bullet.disabled = !folds;
	if (folds) {
		bullet.ariaLabel = t("mapFold");
		bullet.ariaExpanded = String(!idea(id).collapsed);
		bullet.onclick = () => editAll([id], { collapsed: !idea(id).collapsed });
	}
	line.append(bullet, ...content(id));
	return line;
}

// Shows which rows are selected, the last one picked being brought on the screen
export function markRow() {
	if (!outlined()) return;
	for (const line of /** @type {NodeListOf<HTMLElement>} */ ($("map-rows").querySelectorAll(".map-row"))) {
		line.classList.toggle("selected", board.picked.has(line.dataset.id));
		if (line.dataset.id === board.selected) line.scrollIntoView({ block: "nearest" });
	}
}

/** @param {string} key One of the four arrows */
export function goInOutline(key) {
	const rows = /** @type {HTMLElement[]} */ ([...$("map-rows").children]).map(({ dataset }) => dataset.id);
	const id = board.selected || rows[0];
	if (key === "ArrowUp" || key === "ArrowDown") {
		const next = board.selected ? rows[rows.indexOf(id) + (key === "ArrowUp" ? -1 : 1)] : id;
		if (next) select(next);
	} else if (listing === "tasks") return;
	else if (key === "ArrowRight") {
		if (idea(id).collapsed) editAll([id], { collapsed: false });
		else if (shown(id).length) select(shown(id)[0]);
	} else if (kids(id).length && !idea(id).collapsed && id !== map.root) editAll([id], { collapsed: true });
	else if (idea(id).parent) select(idea(id).parent);
}

