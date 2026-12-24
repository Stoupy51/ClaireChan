// @ts-check

import { $ } from "../dom.js";
import { t } from "../i18n.js";
import { link, works } from "../live/works.js";
import { above, branch, commit, idea, map } from "./model.js";
import { board, placeTools, reveal } from "./view.js";
import { markRow } from "./outline.js";
import { openPanel, updateTools } from "./tools.js";

// Which ideas are selected, or which connection, and the two modes a finger needs where a mouse holds a key:
// picking several ideas one tap after another, and picking the idea a connection goes to

export const mode = {
	/** @type {"" | "several" | "connect" | "work"} */
	kind: "",
	// The idea a new connection starts from, or the conversation whose session works on the idea pressed next
	from: "",
};

// Selects one idea alone, or none
export function select(id) {
	board.selected = id;
	pickAll(id ? [id] : []);
	if (id) reveal(id);
}

// Adds an idea to the selected ones, or takes it out
export function pick(id) {
	const picked = new Set(board.picked);
	if (!picked.delete(id)) picked.add(id);
	pickAll([...picked]);
}

/** @param {string[]} ids */
export function pickAll(ids) {
	board.picked = new Set(ids);
	if (!board.picked.has(board.selected)) board.selected = ids.at(-1) || "";
	board.link = null;
	show();
}

/** @param {{ from: string, index: number }} link */
export function selectLink(link) {
	board.selected = "";
	board.picked.clear();
	board.link = link;
	show();
	openPanel("link");
}

function show() {
	for (const [id, node] of board.nodes) node.classList.toggle("selected", board.picked.has(id));
	for (const line of /** @type {NodeListOf<SVGElement>} */ ($("links").querySelectorAll(".map-link"))) {
		line.classList.toggle("selected", line.dataset.from === board.link?.from && Number(line.dataset.index) === board.link.index);
	}
	markRow();
	$("map-style").hidden = true;
	if (mode.kind === "several") $("map-hint-text").textContent = t("mapSeveral", board.picked.size);
	updateTools();
	placeTools();
}

// The selected ideas without those that lie in the branch of another one, in the order of the map, the root left out
export function tops() {
	return branch(map.root).filter((id) => id !== map.root && board.picked.has(id) && !above(id).some((each) => board.picked.has(each)));
}

/** @param {"several" | "connect"} kind */
export function enter(kind) {
	mode.kind = kind;
	mode.from = board.selected;
	$("map-hint").hidden = false;
	$("map-hint-text").textContent = kind === "several" ? t("mapSeveral", board.picked.size) : t("mapConnectTo");
}

// Has the next idea pressed be the one the session of a conversation works on
/** @param {string} conversation @param {string} name */
export function pickWork(conversation, name) {
	mode.kind = "work";
	mode.from = conversation;
	$("map-hint").hidden = false;
	$("map-hint-text").textContent = t("mapWorkPick", name);
}

export function leaveMode() {
	mode.kind = "";
	$("map-hint").hidden = true;
}

// Ends a connection on the idea pressed, or gives it to the session that works on it, and says whether the press was for that
export function pressed(id) {
	if (mode.kind === "work") {
		leaveMode();
		link(mode.from, map.id, id);
		works.open(mode.from);
		return true;
	}
	if (mode.kind !== "connect") return false;
	const { from } = mode;
	leaveMode();
	const links = idea(from)?.links || [];
	if (id === from || !idea(from) || links.some(({ to }) => to === id)) return true;
	commit([{ op: "edit", id: from, links: [...links, { to: id }] }]);
	selectLink({ from, index: links.length });
	return true;
}

