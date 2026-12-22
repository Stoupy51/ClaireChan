// @ts-check

import { $, element } from "../dom.js";
import { t } from "../i18n.js";
import { editAll, idea, isFloating, kids, map } from "./model.js";
import { board, cssColor, placeTools } from "./view.js";
import { addChild, addFloating, addSibling, editIdea, fold, remove, removeLink } from "./edit.js";
import { enter, leaveMode, tops } from "./selection.js";
import { attachToRoot, detach } from "./gestures.js";
import { copyStyle, hasStyle, pasteStyle, takeFiles } from "./clipboard.js";

// The toolbar of the selected ideas, its menu, and the panel that opens beside them: their color, shape and frame, their icons,
// the look of a connection, or the theme of the map

const COLORS = ["blue", "purple", "pink", "red", "orange", "yellow", "lime", "green", "teal", "sky", "white", "gray", "dark"];
const SHAPES = ["", "plain", "line", "rect", "rounded", "pill"];
const THEMES = ["", "ocean", "forest", "candy", "night", "mono"];
const LINES = ["", "curved", "straight"];
const FONTS = ["", "serif", "rounded", "hand", "mono"];
const ARROWS = ["", "both", "none"];
// By row: priorities and progress, marks, things, moods
const ICONS = [
	"1️⃣ 2️⃣ 3️⃣ 4️⃣ 5️⃣ ⏳ 🚧 ✅", "⭐ ❗ ❓ ⚠️ ❌ 🔥 📌 🚩", "💡 🎯 📅 ⏰ 📞 ✉️ 🔗 🔒", "💰 🛒 🏠 ✈️ 🚗 🎁 🎮 🎵",
	"📚 📝 📷 🎬 💻 📱 🔧 🧪", "👍 👎 ❤️ 😀 😍 🤔 😢 🎉",
].map((row) => row.split(" "));
const GRAPHEMES = new Intl.Segmenter(undefined, { granularity: "grapheme" });

export function updateTools() {
	const id = board.selected;
	const onRoot = id === map.root && board.picked.size === 1;
	for (const button of /** @type {NodeListOf<HTMLButtonElement>} */ ($("map-tools").querySelectorAll("button[data-act]"))) {
		const { act } = button.dataset;
		button.disabled = !["child", "more"].includes(act) && (!id || (onRoot && ["sibling", "remove"].includes(act)));
	}
	$("map-fold").hidden = ![...board.picked].some((each) => each !== map.root && kids(each).length);
}

function updateMenu() {
	const id = board.selected;
	const floating = tops().map(isFloating);
	const shown = {
		attach: id, unimage: id && idea(id).image, connect: id, copyStyle: id, pasteStyle: id && hasStyle(),
		detach: floating.includes(false), reattach: floating.includes(true),
	};
	for (const [act, applies] of Object.entries(shown)) {
		/** @type {HTMLElement} */ ($("map-more-menu").querySelector(`[data-act="${act}"]`)).hidden = !applies;
	}
}

// What each button of the toolbar and each line of its menu does
const ACTS = {
	child: () => addChild(),
	sibling: () => addSibling(true),
	edit: () => editIdea(board.selected, "title"),
	task: () => cycleTask(),
	style: () => togglePanel("style"),
	icons: () => togglePanel("icons"),
	details: () => editIdea(board.selected, "details"),
	image: () => $("map-file").click(),
	fold: () => fold(),
	remove: () => remove(),
	attach: () => $("map-attach").click(),
	unimage: () => editAll([board.selected], { image: "" }),
	floating: () => addFloating(),
	connect: () => enter("connect"),
	several: () => enter("several"),
	detach: () => detach(),
	reattach: () => attachToRoot(),
	copyStyle: () => copyStyle(),
	pasteStyle: () => pasteStyle(),
};

export function wireTools() {
	const more = $("map-more-menu");
	for (const bar of [$("map-tools"), more]) {
		bar.addEventListener("click", (event) => {
			const { act } = /** @type {HTMLElement} */ (/** @type {HTMLElement} */ (event.target).closest("button[data-act]"))?.dataset || {};
			if (bar === more && act) more.hidePopover();
			ACTS[act]?.();
		});
	}
	more.addEventListener("beforetoggle", (event) => {
		if (/** @type {ToggleEvent} */ (event).newState !== "open") return;
		$("map-style").hidden = true;
		updateMenu();
	});
	more.addEventListener("toggle", () => {
		// Above its button, else under it, inside the screen
		const { left, top, bottom, width } = $("map-more").getBoundingClientRect();
		const over = top - more.offsetHeight - 10;
		more.style.left = `${Math.max(8, Math.min(left + width / 2 - more.offsetWidth / 2, innerWidth - more.offsetWidth - 8))}px`;
		more.style.top = `${over > 8 ? over : Math.max(8, Math.min(bottom + 10, innerHeight - more.offsetHeight - 8))}px`;
	});
	for (const input of [$("map-file"), $("map-attach")]) {
		input.onchange = () => {
			const { files } = /** @type {HTMLInputElement} */ (input);
			if (board.selected) takeFiles(board.selected, [...files], { attach: input.id === "map-attach" });
			/** @type {HTMLInputElement} */ (input).value = "";
		};
	}
	$("map-hint-end").onclick = leaveMode;
}

// An idea that is no task becomes one to do, then done, then no task again
export function cycleTask() {
	const id = board.selected;
	if (id) editAll([...board.picked], { task: { "": "todo", todo: "done", done: "" }[idea(id).task || ""] });
}

// The panel

const PANELS = { style: stylePanel, icons: iconsPanel, link: linkPanel, theme: themePanel };

/** @param {keyof typeof PANELS} name */
export function openPanel(name) {
	if (map.past) return;
	const panel = $("map-style");
	panel.dataset.panel = name;
	panel.replaceChildren(...PANELS[name]());
	panel.hidden = false;
	placeTools();
}

/** @param {keyof typeof PANELS} name */
export function togglePanel(name) {
	const panel = $("map-style");
	if (panel.hidden || panel.dataset.panel !== name) openPanel(name);
	else panel.hidden = true;
}

const heading = (/** @type {string} */ key) => element("h4", "", t(key));

// Every color, after the choices that are none
/** @param {string} current @param {[string, string][]} others Their values and their names @param {(color: string) => void} apply */
function swatches(current, others, apply) {
	const colors = element("div", "swatches");
	for (const [color, name] of [...others, ...COLORS.map((each) => [each, each])]) {
		const swatch = element("button", `swatch-color${COLORS.includes(color) ? "" : ` ${color || "auto"}`}`);
		swatch.type = "button";
		swatch.title = swatch.ariaLabel = name;
		swatch.ariaPressed = String(color === current);
		if (COLORS.includes(color)) swatch.style.setProperty("--c", cssColor(color));
		swatch.onclick = () => apply(color);
		colors.append(swatch);
	}
	const custom = element("input", "custom-color");
	custom.type = "color";
	custom.title = custom.ariaLabel = t("mapCustomColor");
	if (current.startsWith("#")) custom.value = current;
	custom.onchange = () => apply(custom.value);
	colors.append(custom);
	return colors;
}

// A row of choices, each worded by `<prefix>_<value>`, the empty one being `auto`
/** @param {string} prefix @param {string[]} values @param {string} current @param {(value: string) => void} apply */
function choices(prefix, values, current, apply) {
	const row = element("div", "shapes");
	for (const value of values) {
		const button = element("button", "shape", t(`${prefix}_${value || "auto"}`));
		button.type = "button";
		button.dataset.value = value;
		button.ariaPressed = String(value === current);
		button.onclick = () => apply(value);
		row.append(button);
	}
	return row;
}

// A panel shows what it just changed: the ideas are drawn again by then
/** @param {keyof typeof PANELS} name @param {string[]} ids @param {Partial<import("./model.js").Idea>} fields */
function applied(name, ids, fields) {
	editAll(ids, fields);
	openPanel(name);
}

function stylePanel() {
	const { color = "", shape = "", boundary = "" } = idea(board.selected);
	const apply = (/** @type {Partial<import("./model.js").Idea>} */ fields) => applied("style", [...board.picked], fields);
	return [
		heading("mapColor"), swatches(color, [["", t("mapAutomatic")]], (value) => apply({ color: value })),
		heading("mapShape"), choices("mapShape", SHAPES, shape, (value) => apply({ shape: value })),
		heading("mapBoundary"),
		swatches(boundary, [["none", t("mapNoBoundary")], ["auto", t("mapAutomatic")]], (value) => apply({ boundary: value === "none" ? "" : value })),
	];
}

function iconsPanel() {
	const icons = idea(board.selected).icons || "";
	const worn = [...GRAPHEMES.segment(icons)].map(({ segment }) => segment);
	const apply = (/** @type {string} */ value) => applied("icons", [...board.picked], { icons: value });
	const grid = element("div", "icon-grid");
	for (const icon of ICONS.flat()) {
		const button = element("button", "", icon);
		button.type = "button";
		button.ariaPressed = String(worn.includes(icon));
		button.onclick = () => apply(worn.includes(icon) ? worn.filter((each) => each !== icon).join("") : icons + icon);
		grid.append(button);
	}
	const own = element("input", "icon-own");
	own.value = icons;
	own.placeholder = own.ariaLabel = t("mapAnyIcon");
	own.onchange = () => apply([...GRAPHEMES.segment(own.value)].map(({ segment }) => segment).filter((each) => /\p{Extended_Pictographic}|\p{Regional_Indicator}|\u20e3/u.test(each)).join(""));
	return [heading("mapIcons"), grid, own];
}

function linkPanel() {
	const { from, index } = board.link;
	const { links } = idea(from);
	const link = links[index];
	const apply = (/** @type {Partial<Protocol.ToClient.Link>} */ fields) => {
		editAll([from], { links: links.map((each, place) => (place === index ? { ...each, ...fields } : each)) });
		openPanel("link");
	};
	const label = element("input", "icon-own");
	label.value = link.label || "";
	label.placeholder = label.ariaLabel = t("mapLinkLabel");
	label.onchange = () => apply({ label: label.value.trim() });
	const drop = element("button", "shape danger", t("mapRemoveLabel"));
	drop.type = "button";
	drop.onclick = removeLink;
	return [
		heading("mapConnection"), label, choices("mapArrows", ARROWS, link.arrows || "", (arrows) => apply({ arrows })),
		swatches(link.color || "", [["", t("mapAutomatic")]], (color) => apply({ color })), drop,
	];
}

function themePanel() {
	const { theme = "", line = "", font = "" } = idea(map.root);
	const apply = (/** @type {Partial<import("./model.js").Idea>} */ fields) => applied("theme", [map.root], fields);
	const themes = element("div", "themes");
	for (const value of THEMES) {
		const button = element("button", "theme");
		button.type = "button";
		button.dataset.theme = value;
		button.ariaPressed = String(value === theme);
		const sample = element("span", "theme-sample");
		for (const color of ["blue", "pink", "orange", "green"]) {
			const dot = element("i");
			dot.style.background = cssColor(color);
			sample.append(dot);
		}
		button.append(sample, element("span", "", t(`mapTheme_${value || "auto"}`)));
		button.onclick = () => apply({ theme: value });
		themes.append(button);
	}
	return [
		heading("mapTheme"), themes, heading("mapLines"), choices("mapLine", LINES, line, (value) => apply({ line: value })),
		heading("mapFont"), choices("mapFont", FONTS, font, (value) => apply({ font: value })),
	];
}

// A panel that lost what it was about closes, as when another device deleted the idea
export function checkPanel() {
	const panel = $("map-style");
	const about = { link: Boolean(board.link), theme: Boolean(map.root) }[panel.dataset.panel] ?? Boolean(board.selected);
	if (!about) panel.hidden = true;
}

