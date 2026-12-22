// @ts-check

import { $ } from "../dom.js";
import { t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { shrink } from "../attachments.js";
import { branch, commit, depth, editAll, idea, map, newId } from "./model.js";
import { board, colorOf } from "./view.js";
import { isEditing, remove, status } from "./edit.js";
import { select, tops } from "./selection.js";

// Copy, cut and paste: branches go out as an indented outline; what comes in is a picture or files for the selected idea,
// the branches this page copied, or lines of text that become ideas, nested by their indentation

/** @typedef {import("./model.js").Idea} Idea */

/** @type {{ text: string, ideas: Idea[] } | null} */
let clip = null;
/** @type {Partial<Idea> | null} The look of the last idea copied */
let style = null;

/** @param {ClipboardEvent} event */
export function onClipboard(event) {
	if (isEditing() || !map.id || $("maps").hidden || board.slide || /** @type {HTMLElement} */ (event.target).closest("input, textarea, dialog")) return;
	if (event.type === "paste") {
		if (!map.past) paste(event);
		return;
	}
	const ids = board.picked.has(map.root) ? [map.root] : tops();
	if (!ids.length) return;
	event.preventDefault();
	const text = ids.flatMap((top) => branch(top).map((id) => `${"\t".repeat(depth(id) - depth(top))}${idea(id).title.replace(/\n/g, " ")}`)).join("\n");
	clip = { text, ideas: ids.flatMap(branch).map(idea) };
	copyStyle();
	event.clipboardData.setData("text/plain", text);
	if (event.type === "cut" && !map.past) remove();
}

/** @param {ClipboardEvent} event */
function paste(event) {
	const parent = board.selected || map.root;
	event.preventDefault();
	const files = [...event.clipboardData.files];
	if (files.length) {
		takeFiles(parent, files);
		return;
	}
	const text = event.clipboardData.getData("text/plain").replace(/\r/g, "");
	const copied = clip?.text === text ? clip.ideas : outlineIdeas(text);
	if (!copied.length) return;
	const fresh = new Map(copied.map((each) => /** @type {[string, string]} */ ([each.id, newId()])));
	/** @type {import("./model.js").Change[]} */
	const changes = copied.map((each) => {
		// The ideas whose parent is not pasted with them go under the selected idea, where the layout places them
		const inside = fresh.has(each.parent);
		const links = (each.links || []).map((link) => ({ ...link, to: fresh.get(link.to) ?? link.to }));
		return { op: "add", idea: { ...each, links, id: fresh.get(each.id), parent: fresh.get(each.parent) ?? parent, side: inside ? each.side : "", at: null } };
	});
	if (idea(parent).collapsed) changes.unshift({ op: "edit", id: parent, collapsed: false });
	commit(changes);
	select(fresh.get(copied[0].id));
}

// Lines of text as ideas, each under the last line less indented than itself, a list marker taken off
/** @param {string} text @returns {Idea[]} */
function outlineIdeas(text) {
	const open = [{ indent: -1, id: "" }];
	const ideas = [];
	for (const line of text.split("\n").filter((each) => each.trim())) {
		const indent = line.match(/^\s*/)[0].replace(/\t/g, "  ").length;
		while (open.at(-1).indent >= indent) open.pop();
		const id = newId();
		const [, box, title] = line.trim().match(/^(?:[-*+]\s+(?:\[([ xX])\]\s+)?)?(.*)$/);
		ideas.push({ id, parent: open.at(-1).id, title, ...(box ? { task: box === " " ? "todo" : "done" } : {}) });
		open.push({ indent, id });
	}
	return ideas;
}

// The look of an idea, given to others

export const hasStyle = () => Boolean(style);

export function copyStyle() {
	const id = board.selected;
	if (id) style = { color: id === map.root ? "" : colorOf(id), shape: idea(id).shape || "", boundary: idea(id).boundary || "" };
}

export function pasteStyle() {
	if (style && board.picked.size) editAll([...board.picked], style);
}

// Files, pasted, dropped or picked: a first picture shows on the idea, unless it is to `attach`, and the rest is attached to it

/** @param {string} id @param {File[]} files @param {{ attach?: boolean }} [how] */
export async function takeFiles(id, files, { attach = false } = {}) {
	if (map.past || !files.length) return;
	const open = map.id;
	const picture = attach ? undefined : files.find((file) => file.type.startsWith("image/"));
	try {
		const image = picture && await sendPicture(picture);
		const kept = [];
		for (const file of files.filter((each) => each !== picture)) {
			status(t("mapSending", file.name));
			kept.push(await sendFile(file));
		}
		// The user may have left the map, or another device deleted the idea, while the files went
		if (map.id !== open || !idea(id)) return;
		editAll([id], { ...(image ? { image } : {}), ...(kept.length ? { files: [...idea(id).files || [], ...kept] } : {}) });
		if (kept.length) status(t("mapAttached", kept.map(({ name }) => name).join(", ")));
	} catch (error) {
		status(t("mapFileFailed", reason(error)));
	}
}

/** @param {File} file @returns {Promise<string>} */
async function sendPicture(file) {
	const { type, data } = await shrink(file);
	const answer = await api("/api/map-images", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ type, data }) });
	return (await answer.json()).name;
}

/** @param {File} file @returns {Promise<Protocol.ToClient.Attachment>} */
export async function sendFile(file) {
	const { file: name } = await (await api("/api/map-files", { method: "POST", body: file })).json();
	return { file: name, name: file.name, type: file.type, size: file.size };
}

