// @ts-check

import { $, element } from "../dom.js";
import { api, reason } from "../hub.js";
import { idea, kids, map } from "./model.js";
import { board } from "./view.js";
import { status } from "./edit.js";

// The open map taken out of the hub: as a picture of the board, a folded branch staying folded,
// or as text with every branch and the pictures inside the file. A phone saves a PDF from its print dialog

// Room for what sticks out of the ideas at the edges, as the fold handles do
const MARGIN = 48;
// What a phone holds in one canvas
const MAX_PIXELS = 16_000_000;

const exporters = {
	png: async () => download(await rasterized("image/png"), "png"),
	jpg: async () => download(await rasterized("image/jpeg"), "jpg"),
	print: printed,
	md: async () => download(new Blob([await markdown()], { type: "text/markdown" }), "md"),
	mermaid: async () => download(new Blob([mermaid()], { type: "text/markdown" }), "mermaid.md"),
};

export function wireExport() {
	const menu = $("map-export-menu");
	menu.onclick = async (event) => {
		const format = /** @type {HTMLElement} */ (event.target).dataset.format;
		if (!format) return;
		menu.hidePopover();
		try {
			await exporters[format]();
		} catch (error) {
			status(reason(error));
		}
	};
}

function download(blob, extension) {
	const link = element("a");
	link.href = URL.createObjectURL(blob);
	link.download = `${idea(map.root).title.split("\n")[0].replace(/[\\/:*?"<>|]/g, " ").trim() || "map"}.${extension}`;
	link.click();
	setTimeout(() => URL.revokeObjectURL(link.href), 60_000);
}

async function printed() {
	const picture = element("img", "print-map");
	picture.src = URL.createObjectURL(await rasterized("image/png"));
	await picture.decode();
	document.body.append(picture);
	addEventListener("afterprint", () => {
		picture.remove();
		URL.revokeObjectURL(picture.src);
	}, { once: true });
	print();
}

const asDataUrl = (/** @type {Blob} */ blob) => new Promise((resolve) => {
	const reader = new FileReader();
	reader.onload = () => resolve(String(reader.result));
	reader.readAsDataURL(blob);
});

// The policy of the page lets it fetch the hub's pictures, never a `blob:` of its own
const picture = async (name) => asDataUrl(await (await api(`/api/images/${encodeURIComponent(name)}`)).blob());

// The board drawn into an SVG, each element keeping the style it has on screen, then into a canvas
async function rasterized(type) {
	const { x, y, width: w, height: h } = /** @type {any} */ ($("links")).getBBox();
	const places = [...board.places.values(), { x, y, w, h }];
	const left = Math.min(...places.map((place) => place.x)) - MARGIN;
	const top = Math.min(...places.map((place) => place.y)) - MARGIN;
	const width = Math.ceil(Math.max(...places.map((place) => place.x + place.w)) + MARGIN - left);
	const height = Math.ceil(Math.max(...places.map((place) => place.y + place.h)) + MARGIN - top);

	const sheet = styledCopy($("sheet"));
	sheet.style.transform = `translate(${-left}px, ${-top}px)`;
	for (const node of /** @type {NodeListOf<HTMLElement>} */ (sheet.querySelectorAll(".idea"))) {
		const image = node.querySelector("img");
		if (image) image.src = await picture(idea(node.dataset.id).image);
	}
	// An SVG read as a picture loads nothing: the display font goes inside it
	const font = await asDataUrl(await (await fetch("/static/bricolage.woff2")).blob());
	const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${width}" height="${height}">
		<style>@font-face { font-family: "Bricolage Grotesque"; font-weight: 200 800; src: url(${font}); }</style>
		<foreignObject width="100%" height="100%">${new XMLSerializer().serializeToString(sheet)}</foreignObject></svg>`;
	const drawn = new Image();
	drawn.src = `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg)}`;
	await drawn.decode();

	const scale = Math.min(2, Math.sqrt(MAX_PIXELS / (width * height)));
	const canvas = element("canvas");
	canvas.width = Math.round(width * scale);
	canvas.height = Math.round(height * scale);
	const context = canvas.getContext("2d");
	context.fillStyle = getComputedStyle($("map-area")).backgroundColor;
	context.fillRect(0, 0, canvas.width, canvas.height);
	context.drawImage(drawn, 0, 0, canvas.width, canvas.height);
	return new Promise((resolve) => canvas.toBlob(resolve, type, 0.92));
}

/** @returns {HTMLElement} A copy of `original` and what it holds, without the marks of the editor. */
function styledCopy(original) {
	const marked = [...original.querySelectorAll(".idea.selected, .idea.found")].map((node) => ({ node, classes: node.className }));
	for (const { node } of marked) node.classList.remove("selected", "found");
	const copy = original.cloneNode(true);
	const copies = [copy, ...copy.querySelectorAll("*")];
	[original, ...original.querySelectorAll("*")].forEach((node, index) => {
		const style = getComputedStyle(node);
		copies[index].setAttribute("style", Array.from(style, (name) => `${name}:${style.getPropertyValue(name)}`).join(";"));
	});
	for (const { node, classes } of marked) node.className = classes;
	return copy;
}

// The root as the title, the branches as a nested list, tasks as boxes, each idea with its picture, its note and what else it carries under it
async function markdown() {
	const lines = [`# ${idea(map.root).title.replaceAll("\n", " ")}`, ""];
	const add = async (id, indent) => {
		const { title, note, image, icons, task, due, comments = [], files = [], links = [] } = idea(id);
		const box = task ? `[${task === "done" ? "x" : " "}] ` : "";
		if (id !== map.root) lines.push(`${indent}- ${box}${icons ? `${icons} ` : ""}${title.replaceAll("\n", `\\\n${indent}  `)}${due ? ` (${due})` : ""}`);
		const under = id === map.root ? "" : `${indent}  `;
		const linked = links.filter(({ to }) => idea(to)).map(({ to, label }) => `-> ${idea(to).title.split("\n")[0]}${label ? ` (${label})` : ""}`);
		if (image) lines.push("", `${under}![](${await picture(image)})`, "");
		if (note) lines.push("", ...note.split("\n").map((line) => under + line), "");
		for (const { text } of comments) lines.push("", ...text.split("\n").map((line) => `${under}> ${line}`), "");
		for (const extra of [...files.map(({ name }) => name), ...linked]) lines.push("", under + extra, "");
		for (const child of kids(id)) await add(child, id === map.root ? "" : `${indent}  `);
	};
	await add(map.root, "");
	return `${lines.join("\n").replace(/\n{3,}/g, "\n\n").trimEnd()}\n`;
}

// A `mindmap` diagram of Mermaid, in a fenced block that GitHub and most editors draw
function mermaid() {
	// An idea without a title keeps a space: a label cannot be empty
	const label = (id) => `"${idea(id).title.replaceAll('"', "#quot;").replaceAll("\n", "<br/>") || " "}"`;
	const lines = ["```mermaid", "mindmap", `  root((${label(map.root)}))`];
	let count = 0;
	const add = (id, indent) => {
		for (const child of kids(id)) {
			lines.push(`${indent}n${++count}[${label(child)}]`);
			add(child, `${indent}  `);
		}
	};
	add(map.root, "    ");
	return `${[...lines, "```"].join("\n")}\n`;
}

