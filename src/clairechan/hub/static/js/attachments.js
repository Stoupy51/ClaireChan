// @ts-check

import { state } from "./state.js";
import { $, element, grow, onSwipe } from "./dom.js";
import { t } from "./i18n.js";
import { api, reason, send } from "./hub.js";
import { notice, toBottom } from "./thread.js";
import { preferred } from "./machines.js";
import { read } from "./reader.js";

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
		if (!file.type.startsWith("image/")) continue;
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
	// Asked to show a file, the PC answers with its path, or with none once it is gone
	if (!items && message.request === viewer.path) {
		$("viewer-path").textContent = `${viewer.path} - ${t(message.paths?.length ? "shownOnPc" : "notOnPc")}`;
	}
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
		image.onclick = () => view(attachment.url, state.attachments.map(({ url }) => url));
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
	if (name.startsWith("data:image/") || name.startsWith("blob:")) return Promise.resolve(name);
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

// A video or sound in a player of its own, closed by its button, the page's copy freed with it
export function play(url, name) {
	const dialog = element("dialog", "player");
	dialog.ariaLabel = name;
	const player = element("video");
	Object.assign(player, { src: url, controls: true, autoplay: true, playsInline: true });
	const form = element("form");
	form.method = "dialog";
	form.append(element("span", "", name), element("button", "", t("close")));
	dialog.append(player, form);
	player.onerror = () => {
		const why = element("div", "alert", t(player.error.code === MediaError.MEDIA_ERR_NETWORK ? "videoLost" : "videoUnplayable"));
		why.role = "alert";
		player.replaceWith(why);
	};
	dialog.onclose = () => {
		// Without a source, the browser stops fetching what is left
		player.removeAttribute("src");
		player.load();
		dialog.remove();
		URL.revokeObjectURL(url);
	};
	document.body.append(dialog);
	dialog.showModal();
}

// A video or page a reply names: in code, as the target of a link, between quotes, or as a bare path, a Windows one holding spaces
const FILE_PATH = /`([^`\n"<>|*?]+\.(?:mp4|webm|mov|m4v|html))`|\]\(<?([^)>\n]+\.(?:mp4|webm|mov|m4v|html))>?\)|(?:«\s*|")([^«»"`\n<>|*?]+\.(?:mp4|webm|mov|m4v|html))(?:\s*»|")|((?:(?<![\p{L}\p{N}_])[a-z]:[\\/][^\n"'`<>|*?]*?|(?:~?\/)?[\p{L}\p{N}_.\\/-]*[\p{L}\p{N}_-])\.(?:mp4|webm|mov|m4v|html))\b/giu;

// Whether the machine has a file a message names, asked once: any trouble but its absence keeps the button, whose touch tells it
const held = new Map();

// A button per video or page the text names, shown once the conversation's machine has the file, which it is asked for on a touch
export function fileButtons(conversation, text) {
	const paths = new Map();
	for (const match of text.replace(/https?:\/\/\S+/g, "").matchAll(FILE_PATH)) {
		const path = match[1] || match[2] || match[3] || match[4];
		const name = path.split(/[\\/]/).at(-1);
		// A file named alone and by its path is one, asked by its path
		if (!(paths.get(name)?.length >= path.length)) paths.set(name, path);
	}
	return [...paths].map(([name, path]) => {
		const url = `/api/conversations/${encodeURIComponent(conversation)}/video?path=${encodeURIComponent(path)}`;
		const isPage = /\.html$/i.test(name);
		const label = isPage ? t("openPage", name) : `▶ ${name}`;
		const button = element("button", "video", label);
		button.type = "button";
		button.hidden = true;
		// Keyed by the message too, as a later one may name a file written meanwhile
		const key = `${url} ${text}`;
		if (!held.has(key)) held.set(key, api(url).then(() => true, (error) => error.status !== 404));
		held.get(key).then((has) => {
			button.hidden = !has;
			// An absence is asked again by a later render, as the file may be written meanwhile
			if (!has) window.setTimeout(() => held.delete(key), 10_000);
			if (state.stick) toBottom();
		});
		button.onclick = async () => {
			button.disabled = true;
			button.textContent = t("videoLoading", name);
			try {
				const address = (await (await api(url)).json()).url;
				if (isPage) read(address, name, path);
				else play(address, name);
				button.textContent = label;
			} catch (error) {
				button.textContent = t("videoFailed", name, reason(error));
			}
			button.disabled = false;
		};
		return button;
	});
}

// The viewer goes through every picture of the conversation in the thread's order, or the ones waiting in the composer
const viewer = { names: [], index: 0, path: "" };

// How much the picture is grown and where it was moved, the fingers or the mouse button held on it, and whether they moved
const zoom = { scale: 1, x: 0, y: 0, fingers: new Map(), from: [0, 0], moved: false };
const MAX_ZOOM = 8;

// Grows the picture by `factor` around the point `at` of the screen, which moves by `by`, 0 giving it its own size back.
// It stays centred on a side it does not fill, and never leaves a gap on one it does
function zoomPicture(factor, at = [0, 0], by = [0, 0]) {
	const image = $("viewer-image");
	const scale = Math.min(MAX_ZOOM, Math.max(1, zoom.scale * factor));
	const sizes = [image.offsetWidth, image.offsetHeight];
	const screen = [$("viewer").clientWidth, $("viewer").clientHeight];
	const [x, y] = [zoom.x, zoom.y].map((moved, axis) => {
		const point = at[axis] - screen[axis] / 2;
		const room = Math.max(0, (sizes[axis] * scale - screen[axis]) / 2);
		return Math.min(room, Math.max(-room, point + (moved - point) * scale / zoom.scale + by[axis]));
	});
	Object.assign(zoom, { scale, x, y });
	image.style.transform = scale > 1 ? `translate(${x}px, ${y}px) scale(${scale})` : "";
}

// One finger or the mouse moves a zoomed picture, two fingers zoom it around the middle between them
function dragPicture(event) {
	const last = zoom.fingers.get(event.pointerId);
	if (!last || !event.buttons) return;
	const to = [event.clientX, event.clientY];
	const other = [...zoom.fingers].find(([id]) => id !== event.pointerId)?.[1];
	zoom.fingers.set(event.pointerId, to);
	zoom.moved ||= Boolean(other) || Math.hypot(to[0] - zoom.from[0], to[1] - zoom.from[1]) > 6;
	const by = [to[0] - last[0], to[1] - last[1]];
	if (!other) return zoomPicture(1, [0, 0], by);

	const apart = (finger) => Math.hypot(finger[0] - other[0], finger[1] - other[1]);
	zoomPicture(apart(to) / apart(last), [(last[0] + other[0]) / 2, (last[1] + other[1]) / 2], [by[0] / 2, by[1] / 2]);
}

// Where the file of a picture lies, on the PC or the server: the one a call read, or a reply linked
function picturePath(name) {
	const events = state.events.get(state.current) || [];
	const shown = events.find((event) => event.images?.includes(name));
	if (shown?.kind === "reply") return shown.paths?.[name];
	if (shown?.kind === "result") return events.find((event) => event.kind === "tool" && event.use === shown.use)?.input.file_path;
}

function threadPictures() {
	const events = state.events.get(state.current) || [];
	const names = events.flatMap((event) => (["prompt", "result", "reply"].includes(event.kind) ? event.images || [] : []));
	for (const draft of state.childDrafts.get(state.current) || []) names.push(...draft.images);
	return names;
}

export function view(name, names = threadPictures()) {
	viewer.names = names.includes(name) ? names : [name];
	viewer.index = viewer.names.indexOf(name);
	showPicture();
	/** @type {HTMLDialogElement} */ ($("viewer")).showModal();
}

function showPicture() {
	const name = viewer.names[viewer.index];
	const many = viewer.names.length > 1;
	$("viewer-count").textContent = `${viewer.index + 1}/${viewer.names.length}`;
	$("viewer-count").hidden = $("viewer-previous").hidden = $("viewer-next").hidden = !many;
	viewer.path = picturePath(name) || "";
	const where = /** @type {HTMLButtonElement} */ ($("viewer-path"));
	where.textContent = viewer.path;
	where.hidden = !viewer.path;
	// Only a Windows path is a file of the PC, which alone can show it
	where.disabled = !/^[a-z]:[\\/]/i.test(viewer.path) || !state.runners.includes("pc");
	/** @type {HTMLImageElement} */
	const image = $("viewer-image");
	image.removeAttribute("src");
	zoom.fingers.clear();
	zoomPicture(0);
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
	// A drag is no click, and a click first gives a zoomed picture its own size back
	dialog.onclick = () => {
		if (zoom.moved) return;
		if (zoom.scale > 1) zoomPicture(0);
		else dialog.close();
	};
	$("viewer-close").onclick = () => dialog.close();
	dialog.onwheel = (event) => {
		event.preventDefault();
		const pixels = event.deltaMode === WheelEvent.DOM_DELTA_LINE ? event.deltaY * 40 : event.deltaY;
		zoomPicture(Math.exp(-pixels / 400), [event.clientX, event.clientY]);
	};
	dialog.onpointerdown = (event) => {
		if (/** @type {Element} */ (event.target).closest("button")) return;
		if (!zoom.fingers.size) Object.assign(zoom, { from: [event.clientX, event.clientY], moved: false });
		zoom.fingers.set(event.pointerId, [event.clientX, event.clientY]);
	};
	dialog.onpointermove = dragPicture;
	dialog.onpointerup = dialog.onpointercancel = (event) => zoom.fingers.delete(event.pointerId);
	$("viewer-path").onclick = (event) => {
		event.stopPropagation();
		if (!send({ kind: "reveal", path: viewer.path })) $("viewer-path").textContent = `${viewer.path} - ${t("noConnection")}`;
	};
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
	// A finger on a zoomed picture moves it, without turning the page or closing
	const unzoomed = (act) => () => { if (zoom.scale === 1) act(); };
	onSwipe(dialog, { left: unzoomed(() => turnPicture(1)), right: unzoomed(() => turnPicture(-1)), down: unzoomed(() => dialog.close()) });
}
