// @ts-check

import { element } from "./dom.js";
import { hubText, t, when } from "./i18n.js";
import { api, reason } from "./hub.js";
import { clock } from "./progress.js";

// The background commands of a conversation, asked of its machine again while the dialog shows one that runs.
// The page names a command by its id only: the machine knows which files hold its output

const REFRESH_MS = 2000;

// What a terminal would show of an output: without its colour codes, nor the lines a progress bar wrote over
const printed = (text) => text.replace(/\x1b\[[0-?]*[ -/]*[@-~]/g, "").replace(/\r+\n/g, "\n").replace(/[^\n]*\r/g, "");

/** @param {string} id */
export function showTasks(id) {
	const dialog = element("dialog", "tasks-dialog");
	dialog.ariaLabel = t("tasks");
	const note = element("p", "", t("loading"));
	const list = element("div", "tasks");
	const close = element("button", "", t("close"));
	close.onclick = () => dialog.close();
	dialog.append(element("h1", "", t("tasks")), note, list, close);
	const rows = new Map();
	let opened = "";
	let timer = 0;
	let asked = 0;

	const row = (task) => {
		const details = element("details");
		const summary = element("summary");
		const state = element("span", "task-state");
		const command = element("code", "", task.command);
		summary.append(command, state);
		const output = element("div", "task-output");
		details.append(summary, output);
		details.ontoggle = () => {
			if (details.open) {
				for (const other of rows.values()) if (other.details !== details) other.details.open = false;
				opened = task.id;
				refresh();
			} else if (opened === task.id) opened = "";
		};
		list.prepend(details);
		return { details, state, output };
	};

	const refresh = async () => {
		clearTimeout(timer);
		const request = ++asked;
		try {
			const told = await (await api(`/api/conversations/${encodeURIComponent(id)}/tasks?task=${encodeURIComponent(opened)}`)).json();
			if (request !== asked || !dialog.isConnected) return;
			note.textContent = told.tasks.length ? "" : t("noTasks");
			for (const task of told.tasks) {
				if (!rows.has(task.id)) rows.set(task.id, row(task));
				const { state, output } = rows.get(task.id);
				state.textContent = stateOf(task);
				state.dataset.status = task.status;
				if (task.id === opened) renderOutput(output, told.files);
			}
			if (told.tasks.some((task) => task.status === "running")) timer = setTimeout(refresh, REFRESH_MS);
		} catch (error) {
			if (request === asked) note.textContent = hubText(reason(error));
		}
	};
	dialog.onclose = () => {
		clearTimeout(timer);
		dialog.remove();
	};
	document.body.append(dialog);
	dialog.showModal();
	refresh();
}

function stateOf(task) {
	const end = task.ended || (task.status === "running" ? Date.now() / 1000 : 0);
	return [
		t(`task_${task.status}`) + (task.code ? ` (${task.code})` : ""), end && clock(end - task.started), when(task.started), task.description,
	].filter(Boolean).join(" \u00b7 ");
}

// Each file keeps its block, so that the text selected or scrolled to stays, and one read at its end follows what it gains
function renderOutput(output, files) {
	if (!files.length) output.replaceChildren(element("p", "", t("noTaskOutput")));
	else if (output.querySelectorAll("pre").length !== files.length) {
		output.replaceChildren(...files.flatMap((file) => [element("code", "", file.path), element("p"), element("pre")]));
	}
	files.forEach((file, index) => {
		const block = output.querySelectorAll("pre")[index];
		const text = printed(file.text) || t("emptyTaskOutput");
		if (block.textContent === text) return;
		const atEnd = block.scrollHeight - block.scrollTop - block.clientHeight < 8;
		block.textContent = text;
		block.previousElementSibling.textContent = file.skipped ? t("taskOutputCut", Math.ceil(file.skipped / 1000)) : "";
		if (atEnd) block.scrollTop = block.scrollHeight;
	});
}
