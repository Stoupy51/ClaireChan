// @ts-check

import { $, element } from "./dom.js";
import { dayName, t } from "./i18n.js";
import { send } from "./hub.js";
import { svgIcon } from "./machines.js";
import { remove, rename, renderList, title } from "./conversations.js";
import { notice } from "./thread.js";

// The conversations of the drawer, each under the day it last moved. A row dragged rightwards shows its actions,
// and a day is deleted whole. A leftward drag still closes the drawer

const ACTIONS_WIDTH = 112;
const PENCIL = "M15 5l4 4M4 20l5-1L21 7a2.83 2.83 0 0 0-4-4L5 15z";
const TRASH = "M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13M10 11v5M14 11v5";

/** The conversation whose row shows its actions, kept as the list is drawn again. */
let revealed = "";

export function dayRows(conversations, item) {
	const days = conversations.map((each) => dayName(each.updated));
	return conversations.flatMap((conversation, index) => {
		const row = swipeRow(conversation, item(conversation));
		if (days[index] === days[index - 1]) return [row];
		return [heading(days[index], conversations.filter((_, each) => days[each] === days[index])), row];
	});
}

function heading(day, conversations) {
	const node = element("div", "day");
	node.append(element("span", "", day), iconButton(t("deleteDay", day), TRASH, () => removeDay(day, conversations)));
	return node;
}

function iconButton(label, path, onClick) {
	const button = element("button", "icon small");
	button.type = "button";
	button.ariaLabel = button.title = label;
	button.append(svgIcon(path));
	button.onclick = onClick;
	return button;
}

// Behind a warning of its own, which no "don't ask again" skips
function removeDay(day, conversations) {
	const dialog = element("dialog", "bulk");
	const list = element("ul");
	list.append(...conversations.map((each) => element("li", "", title(each))));
	const cancel = element("button", "", t("cancel"));
	cancel.onclick = () => dialog.close();
	const accept = element("button", "danger", t("deleteDayConfirm", conversations.length));
	accept.onclick = () => {
		if (!conversations.every(({ id }) => send({ kind: "delete", conversation: id }))) notice(t("noConnection"));
		dialog.close();
	};
	dialog.append(element("h1", "", t("deleteDayTitle", day)), element("p", "", t("deleteDayWarning")), list, cancel, accept);
	dialog.onclose = () => dialog.remove();
	document.body.append(dialog);
	dialog.showModal();
}

function reveal(id) {
	revealed = id;
	for (const row of /** @type {NodeListOf<HTMLElement>} */ ($("list").querySelectorAll(".swipe-row"))) {
		row.classList.toggle("revealed", row.dataset.conversation === id);
	}
}

function swipeRow(conversation, item) {
	const row = element("div", "swipe-row");
	row.dataset.conversation = conversation.id;
	row.classList.toggle("revealed", revealed === conversation.id);
	const actions = element("div", "row-actions");
	const act = (action) => () => { reveal(""); action(conversation); };
	actions.append(iconButton(t("rename"), PENCIL, act(rename)), iconButton(t("delete"), TRASH, act(remove)));
	row.append(actions, item);
	// A tap on a row showing its actions puts them away instead of opening the conversation
	row.addEventListener("click", (event) => {
		if (revealed !== conversation.id || actions.contains(/** @type {Node} */ (event.target))) return;
		event.stopPropagation();
		reveal("");
	}, true);
	followFinger(row, item, conversation.id);
	return row;
}

function followFinger(row, item, id) {
	let from = { clientX: 0, clientY: 0 };
	let shown = 0;
	/** @type {number | null} How far the item is dragged, once the drag is the row's and no longer the list's or the drawer's */
	let offset = null;
	row.addEventListener("touchstart", ({ touches }) => {
		from = touches[0];
		shown = revealed === id ? ACTIONS_WIDTH : 0;
		offset = null;
	}, { passive: true });
	row.addEventListener("touchmove", (event) => {
		const dx = event.touches[0].clientX - from.clientX;
		const dy = Math.abs(event.touches[0].clientY - from.clientY);
		if (offset === null && (Math.abs(dx) <= 6 || Math.abs(dx) <= 1.5 * dy || (dx < 0 && !shown))) return;
		event.preventDefault();
		event.stopPropagation();
		offset = Math.max(0, Math.min(ACTIONS_WIDTH, shown + dx));
		row.classList.add("dragging");
		item.style.transform = `translateX(${offset}px)`;
	}, { passive: false });
	const settle = (/** @type {TouchEvent} */ event) => {
		if (offset === null) return;
		// Neither a tap on the item nor a swipe of the drawer
		event.preventDefault();
		event.stopPropagation();
		item.style.transform = "";
		row.classList.remove("dragging");
		reveal(offset > ACTIONS_WIDTH / 2 ? id : "");
		// What the hub told during the drag, which the list left aside
		renderList();
	};
	row.addEventListener("touchend", settle);
	row.addEventListener("touchcancel", settle);
}

