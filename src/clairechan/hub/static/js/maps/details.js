// @ts-check

import { $, PHONE, element } from "../dom.js";
import { stamp, t } from "../i18n.js";
import { api, reason } from "../hub.js";
import { rich } from "../markdown.js";
import { view } from "../attachments.js";
import { editAll, idea, map } from "./model.js";
import { select } from "./selection.js";
import { sendFile } from "./clipboard.js";
import { status } from "./edit.js";

// Everything an idea carries besides its title, in one dialog that Save applies as one step: its task and due date,
// its note, its files and its comments. And the files opened: a video or a sound plays in the page, a picture opens full size,
// anything else is saved on the device

/** @typedef {Protocol.ToClient.Attachment} Attachment */

export const playable = (/** @type {Attachment} */ file) => /^(video|audio)\//.test(file.type);
// The pictures a browser draws without running anything, as an SVG may
const PICTURE = /^image\/(png|jpeg|webp|gif|avif|bmp)$/;

const FIELDS = ["task", "due", "note", "files", "comments"];
/** @type {object | null} What the dialog edits, which tells a file sent for an idea whether the dialog still shows it */
let edited = null;

export function editDetails(id) {
	select(id);
	const { task = "", due = "", note = "", files = [], comments = [] } = idea(id);
	const draft = { task, due, note, files: [...files], comments: [...comments] };
	/** @type {HTMLDialogElement} */
	const dialog = $("map-note");
	$("map-note-title").textContent = idea(id).title.split("\n")[0];

	/** @type {HTMLInputElement} */
	const box = $("map-task");
	/** @type {HTMLInputElement} */
	const done = $("map-task-done");
	/** @type {HTMLInputElement} */
	const day = $("map-due");
	box.checked = Boolean(task);
	done.checked = task === "done";
	day.value = due;
	// A due date makes a task of an idea
	day.oninput = () => { if (day.value) box.checked = true; };
	done.oninput = () => { if (done.checked) box.checked = true; };
	box.oninput = () => { if (!box.checked) done.checked = false; };

	/** @type {HTMLTextAreaElement} */
	const text = $("map-note-text");
	text.value = note;
	text.oninput = () => {
		$("map-note-preview").replaceChildren();
		rich($("map-note-preview"), text.value);
	};
	text.oninput(new InputEvent("input"));

	const listFiles = () => $("map-files").replaceChildren(...draft.files.map((file) => {
		const open = element("button", "map-file-open", `${file.name} (${sizeOf(file.size)})`);
		open.onclick = () => openFile(file);
		return row(open, () => { draft.files.splice(draft.files.indexOf(file), 1); listFiles(); });
	}));
	listFiles();
	/** @type {HTMLInputElement} */
	const added = $("map-files-add");
	const says = $("map-files-says");
	/** @type {HTMLButtonElement} */
	const save = dialog.querySelector("button[value=save]");
	says.textContent = "";
	save.disabled = false;
	edited = draft;
	added.onchange = async () => {
		const chosen = [...added.files];
		added.value = says.textContent = "";
		save.disabled = true;
		for (const file of chosen) {
			says.textContent = t("mapSending", file.name);
			try {
				draft.files.push(await sendFile(file));
				if (edited === draft) says.textContent = "";
			} catch (error) {
				if (edited === draft) says.textContent = t("mapFileFailed", reason(error));
			}
			// The dialog may show another idea by now
			if (edited !== draft) return;
			listFiles();
		}
		save.disabled = false;
	};

	/** @type {HTMLTextAreaElement} */
	const comment = $("map-comment");
	comment.value = "";
	const listComments = () => $("map-comments").replaceChildren(...draft.comments.map((each) => {
		const shown = element("div", "map-comment");
		if (each.at) shown.append(stamp(each.at));
		if (each.by) shown.append(element("strong", "", each.by));
		rich(shown, each.text);
		return row(shown, () => { draft.comments.splice(draft.comments.indexOf(each), 1); listComments(); });
	}));
	listComments();

	dialog.onclose = () => {
		edited = null;
		if (dialog.returnValue !== "save" || !map.ideas.has(id)) return;
		if (comment.value.trim()) draft.comments.push({ text: comment.value.trim(), at: Math.round(Date.now() / 1000) });
		Object.assign(draft, { task: !box.checked ? "" : done.checked ? "done" : "todo", due: box.checked ? day.value : "", note: text.value.trim() });
		const before = { task, due, note, files, comments };
		const changed = FIELDS.filter((field) => JSON.stringify(draft[field]) !== JSON.stringify(before[field]));
		if (changed.length) editAll([id], Object.fromEntries(changed.map((field) => [field, draft[field]])));
	};
	dialog.returnValue = "";
	// On a phone the keyboard would hide what the idea already carries
	text.autofocus = !PHONE.matches;
	dialog.showModal();
}

/** @param {HTMLElement} shown @param {() => void} drop */
function row(shown, drop) {
	const line = element("div", "map-detail");
	const button = element("button", "map-detail-drop", "\u00d7");
	button.ariaLabel = button.title = t("mapRemoveLabel");
	button.onclick = drop;
	line.append(shown, button);
	for (const each of line.querySelectorAll("button")) each.type = "button";
	return line;
}

/** @param {number} bytes */
const sizeOf = (bytes) => (bytes < 1_000_000 ? `${Math.max(1, Math.round(bytes / 1000))} kB` : `${(bytes / 1_000_000).toFixed(1)} MB`);

/** @param {Attachment} file */
export async function openFile(file) {
	try {
		const data = await (await api(`/api/map-files/${file.file}`)).blob();
		const shown = playable(file) || PICTURE.test(file.type);
		const url = URL.createObjectURL(shown ? new Blob([data], { type: file.type }) : data);
		if (playable(file)) play(url, file.name);
		else if (shown) view(url, [url]);
		else {
			const link = element("a");
			link.href = url;
			link.download = file.name;
			link.click();
			setTimeout(() => URL.revokeObjectURL(url), 60_000);
		}
	} catch (error) {
		status(t("mapFileFailed", reason(error)));
	}
}

function play(url, name) {
	const dialog = element("dialog", "map-player");
	dialog.ariaLabel = name;
	const player = element("video");
	Object.assign(player, { src: url, controls: true, autoplay: true, playsInline: true });
	const form = element("form");
	form.method = "dialog";
	form.append(element("span", "", name), element("button", "", t("close")));
	dialog.append(player, form);
	dialog.onclose = () => {
		player.pause();
		dialog.remove();
		URL.revokeObjectURL(url);
	};
	document.body.append(dialog);
	dialog.showModal();
}

