// @ts-check

import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { STILL, card, prune, tint } from "./cards.js";

// The sessions as a column that scrolls, as a phone opens them: the root, then each project above the cards of its sessions

/** @type {Map<string, HTMLElement>} */
const cards = new Map();
/** @type {Map<string, HTMLElement>} */
const sections = new Map();

/**
 * @param {import("./cards.js").Group[]} shown
 * @param {number} now In seconds since 1970
 * @param {string} selected
 */
export function drawColumn(shown, now, selected) {
	const column = $("live-column");
	if (!column.firstChild) column.append(element("div", "live-root", t("liveRoot")));
	prune(cards, shown);
	for (const [project, section] of sections) {
		if (shown.some((group) => group.project === project)) continue;
		section.remove();
		sections.delete(project);
	}

	for (const group of shown) {
		if (!sections.has(group.project)) {
			const section = element("section", "live-group");
			section.append(element("h3", "live-pill", group.project), element("div", "live-leaves"));
			sections.set(group.project, section);
		}
		const section = sections.get(group.project);
		tint(section, group.hue);
		section.style.setProperty("--n", String(group.members.length));
		section.classList.toggle("flow", group.members.some((member) => member.status === "work" || member.status === "ask"));
		const made = group.members.map((member) => {
			const node = card(cards, member, now);
			node.classList.toggle("selected", member.id === selected);
			return node;
		});
		// Put again only when their order changed: a card taken out and back starts what moves on it over
		const leaves = section.lastElementChild;
		if (made.some((node, index) => leaves.children[index] !== node)) leaves.replaceChildren(...made);
	}
	const ordered = shown.map((group) => sections.get(group.project));
	if (ordered.some((section, index) => column.children[index + 1] !== section)) column.replaceChildren(column.firstChild, ...ordered);
}

/**
 * Marks the cards of a message that just went from a session to another
 * @param {string} from
 * @param {string} to
 */
export function flash(from, to) {
	for (const [id, mark] of [[from, "sent"], [to, "received"]]) {
		const node = cards.get(id);
		// Where nothing moves, nothing would take the mark off
		if (!node || STILL.matches) continue;
		node.dataset.letter = mark;
		const posted = (/** @type {AnimationEvent} */ event) => {
			// What else moves on the card ends too
			if (event.animationName !== "live-posted") return;
			delete node.dataset.letter;
			node.removeEventListener("animationend", posted);
		};
		node.addEventListener("animationend", posted);
	}
}
