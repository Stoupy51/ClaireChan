// @ts-check

import { state } from "./state.js";
import { $, element, grow } from "./dom.js";
import { t } from "./i18n.js";
import { api, send } from "./hub.js";
import { notice } from "./thread.js";
import { preferred } from "./machines.js";

// Pictures: shrunk in the page before they leave it, kept by the hub, shown in the thread through its API

const MAX_SIDE = 1600;
const pictures = new Map();

export async function shrink(file) {
	const bitmap = await createImageBitmap(file);
	const scale = Math.min(1, MAX_SIDE / Math.max(bitmap.width, bitmap.height));
	const canvas = document.createElement("canvas");
	canvas.width = Math.round(bitmap.width * scale);
	canvas.height = Math.round(bitmap.height * scale);
	const context = canvas.getContext("2d");
	context.fillStyle = "#fff";
	context.fillRect(0, 0, canvas.width, canvas.height);
	context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
	const blob = await new Promise((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.85));
	const data = await new Promise((resolve) => {
		const reader = new FileReader();
		reader.onload = () => resolve(String(reader.result).split(",")[1]);
		reader.readAsDataURL(blob);
	});
	return { type: "image/jpeg", data, url: URL.createObjectURL(blob) };
}

export async function attach(files) {
	for (const file of files) {
		if (!file.type.startsWith("image/") || state.attachments.length >= 4) continue;
		try {
			state.attachments.push(await shrink(file));
		} catch {
			notice(t("badImage"));
		}
	}
	renderAttachments();
}

// Other files and folders: the PC, which can read them, is asked where they lie, as a browser never tells a dropped file's path;
// the server is sent the files, which the hub keeps where its sessions read them
const FILE_BYTES = 50_000_000;

export function dropped(transfer) {
	const items = [...(transfer?.items || [])].filter((item) => item.kind === "file");
	const entries = items.map((item) => {
		const entry = item.webkitGetAsEntry?.();
		const file = item.getAsFile();
		return { file, name: entry?.name || file?.name || "", folder: Boolean(entry?.isDirectory) };
	});
	attach(entries.filter(({ file, folder }) => file && !folder && file.type.startsWith("image/")).map(({ file }) => file));
	const others = entries.filter(({ file, folder }) => folder || (file && !file.type.startsWith("image/")));
	if (!others.length) return;
	const machine = state.current ? state.conversations.get(state.current)?.runner || preferred() : state.picked || preferred();
	if (machine === "pc") locateOnPc(others);
	else if (machine === "server") others.forEach(upload);
	else notice(t("noFiles"));
}

function locateOnPc(entries) {
	const request = crypto.randomUUID();
	const items = entries.map(({ file, name, folder }) => ({ name, size: file?.size ?? 0, modified: file?.lastModified ?? 0, folder }));
	if (send({ kind: "locate", request, items })) state.locating.set(request, items);
	else notice(t("noConnection"));
}

export function onLocated(message) {
	const items = state.locating.get(message.request);
	if (!items) return;
	state.locating.delete(message.request);
	const paths = message.paths || [];
	insertPaths(paths.filter(Boolean));
	const missing = items.filter((_item, index) => !paths[index]).map((item) => item.name);
	if (missing.length) notice(t("notLocated", missing.join(", ")));
}

async function upload({ file, name, folder }) {
	if (folder) return notice(t("noFolderUpload", name));
	if (file.size > FILE_BYTES) return notice(t("uploadFailed", name, `> ${FILE_BYTES / 1_000_000} MB`));
	try {
		const response = await api(`/api/files?name=${encodeURIComponent(name)}`, { method: "POST", body: file });
		insertPaths([(await response.json()).path]);
	} catch (error) {
		notice(t("uploadFailed", name, error.message));
	}
}

// Absolute paths put where the cursor is in the message, quoted when they hold a space
function insertPaths(paths) {
	if (!paths.length) return;
	/** @type {HTMLTextAreaElement} */
	const box = $("text");
	const text = paths.map((path) => (path.includes(" ") ? `"${path}"` : path)).join(" ");
	const start = box.selectionStart ?? box.value.length;
	const before = box.value.slice(0, start);
	const after = box.value.slice(box.selectionEnd ?? start);
	const spaced = `${before && !/\s$/.test(before) ? " " : ""}${text}${after && !/^\s/.test(after) ? " " : ""}`;
	box.value = before + spaced + after;
	box.selectionStart = box.selectionEnd = before.length + spaced.length;
	grow();
	box.focus();
}

export function clearAttachments() {
	state.attachments.forEach((attachment) => URL.revokeObjectURL(attachment.url));
	state.attachments = [];
	renderAttachments();
}

export function renderAttachments() {
	const box = $("attachments");
	box.hidden = !state.attachments.length;
	box.replaceChildren(...state.attachments.map((attachment, index) => {
		const item = element("div", "attachment");
		const image = element("img");
		image.src = attachment.url;
		image.alt = t("attachedImage");
		const remove = element("button", "", "\u00d7");
		remove.type = "button";
		remove.setAttribute("aria-label", t("removeImage"));
		remove.onclick = () => {
			URL.revokeObjectURL(attachment.url);
			state.attachments.splice(index, 1);
			renderAttachments();
		};
		item.append(image, remove);
		return item;
	}));
}

// A picture of the thread, fetched with the token since an <img> cannot send it, then kept for the page's life
export function source(name) {
	if (name.startsWith("data:image/")) return Promise.resolve(name);
	if (!pictures.has(name)) {
		const loading = api(`/api/images/${encodeURIComponent(name)}`)
			.then((response) => response.blob())
			.then((blob) => URL.createObjectURL(blob));
		loading.catch(() => pictures.delete(name));
		pictures.set(name, loading);
	}
	return pictures.get(name);
}

export function picture(name, alt = t("sentImage")) {
	const image = element("img");
	image.alt = alt;
	image.onclick = (event) => {
		event.preventDefault();
		event.stopPropagation();
		view(name);
	};
	source(name).then((url) => { image.src = url; }, () => {});
	return image;
}

// The viewer goes through every picture of the conversation, sent or returned by a tool, in the thread's order
const viewer = { names: [], index: 0 };

function view(name) {
	const events = state.events.get(state.current) || [];
	viewer.names = events.flatMap((event) => (["prompt", "result"].includes(event.kind) ? event.images || [] : []));
	for (const draft of state.childDrafts.get(state.current) || []) viewer.names.push(...draft.images);
	viewer.index = Math.max(0, viewer.names.indexOf(name));
	if (!viewer.names.length) viewer.names = [name];
	showPicture();
	/** @type {HTMLDialogElement} */ ($("viewer")).showModal();
}

function showPicture() {
	const name = viewer.names[viewer.index];
	const many = viewer.names.length > 1;
	$("viewer-count").textContent = `${viewer.index + 1}/${viewer.names.length}`;
	$("viewer-count").hidden = $("viewer-previous").hidden = $("viewer-next").hidden = !many;
	/** @type {HTMLImageElement} */
	const image = $("viewer-image");
	image.removeAttribute("src");
	source(name).then((url) => {
		if (viewer.names[viewer.index] === name) image.src = url;
	}, () => {});
}

function turnPicture(step) {
	if (viewer.names.length < 2) return;
	viewer.index = (viewer.index + step + viewer.names.length) % viewer.names.length;
	showPicture();
}

export function wireViewer() {
	/** @type {HTMLDialogElement} */
	const dialog = $("viewer");
	dialog.onclick = () => dialog.close();
	for (const [id, step] of /** @type {[string, number][]} */ ([["viewer-previous", -1], ["viewer-next", 1]])) {
		$(id).onclick = (event) => {
			event.stopPropagation();
			turnPicture(step);
		};
	}
	dialog.onkeydown = (event) => {
		if (event.key === "ArrowLeft") turnPicture(-1);
		if (event.key === "ArrowRight") turnPicture(1);
	};
	let start = null;
	dialog.ontouchstart = (event) => { start = event.touches.length === 1 ? event.touches[0] : null; };
	dialog.ontouchend = (event) => {
		const end = event.changedTouches[0];
		if (!start || !end) return;
		const [dx, dy] = [end.clientX - start.clientX, end.clientY - start.clientY];
		start = null;
		if (Math.abs(dx) < 50 || Math.abs(dx) < Math.abs(dy)) return;
		event.preventDefault();
		turnPicture(dx < 0 ? 1 : -1);
	};
}
