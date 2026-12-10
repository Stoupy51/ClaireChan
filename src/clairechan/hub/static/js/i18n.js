// @ts-check

import { en } from "./i18n/en.js";
import { fr } from "./i18n/fr.js";
import { LANG_KEY, SECONDS_KEY, ZONE_KEY, load } from "./state.js";
import { element } from "./dom.js";

// Her words on the phone, in the language the settings pick, else the device's: French for fr*, English otherwise.
// Both sides carry the same keys, `{0}` standing for a value
export const LANG = (load(LANG_KEY) || navigator.language || "en").toLowerCase().startsWith("fr") ? "fr" : "en";
export const LOCALE = LANG === "fr" ? "fr-FR" : navigator.language || "en-US";
export const TEXT = { en, fr };

// Her name as the PC last told it, in place of Claire's in every text, empty to keep Claire's
let herName = "";
// Her face as the PC last told it: the hub's `/face.png` until the page hears from it, Claire's own icon while the hub has none
let herFace = "/face.png";

// An image of her face, which follows the face the PC sends
export function faceImage(className = "") {
	const face = element("img", className);
	face.src = herFace;
	face.alt = "";
	face.dataset.herFace = "";
	return face;
}

export function t(key, ...values) {
	const filled = (TEXT[LANG][key] ?? key).replace(/\{(\d)\}/g, (_, index) => values[index] ?? "");
	// French puts a space before a colon or a question mark, which must not start a line
	const text = LANG === "fr" ? filled.replace(/ (?=[:;?!»])|(?<=«) /g, " ") : filled;
	return herName ? text.replaceAll("Claire", herName) : text;
}

// Her name and face as the PC sent them: the title, every image of her face and every text follow
export function applyAppearance(appearance) {
	herName = appearance?.name || "";
	herFace = appearance?.face || "/static/icon-192.png";
	document.title = herName || "Claire";
	document.getElementById("her-name").textContent = herName || "Claire";
	for (const face of /** @type {NodeListOf<HTMLImageElement>} */ (document.querySelectorAll("img[data-her-face]"))) face.src = herFace;
	translatePage();
}

// The texts the hub sends in English, which the page words in its own language; the old French of the stored history too
const HUB_TEXTS = {
	"Stopped.": "stopped",
	"Arrêté.": "stopped",
	"Conversation compacted.": "compacted",
	"No runner is connected.": "noRunner",
	"A picture could not be read.": "pictureUnreadable",
	"It runs a turn: move it once done.": "turnRunning",
	"The PC is off: its tools can change only while it is connected.": "pcOff",
};
export const hubText = (text) => (HUB_TEXTS[text] ? t(HUB_TEXTS[text]) : text);

// The static page: `data-i18n` words an element's text, `data-i18n-<attribute>` one of its attributes
export function translatePage() {
	document.documentElement.lang = LANG;
	for (const node of /** @type {NodeListOf<HTMLElement>} */ (document.querySelectorAll("[data-i18n]"))) node.textContent = t(node.dataset.i18n);
	for (const attribute of ["aria-label", "title", "placeholder", "alt"]) {
		for (const node of document.querySelectorAll(`[data-i18n-${attribute}]`)) node.setAttribute(attribute, t(node.getAttribute(`data-i18n-${attribute}`)));
	}
}

// When a conversation last moved, in the zone and language of the thread's times: its hour today, else its day
export function when(seconds) {
	const date = new Date(seconds * 1000);
	const timeZone = load(ZONE_KEY) || undefined;
	const day = (moment) => moment.toLocaleDateString(LOCALE, { timeZone });
	return day(date) === day(new Date())
		? date.toLocaleTimeString(LOCALE, { timeZone, hour: "2-digit", minute: "2-digit" })
		: date.toLocaleDateString(LOCALE, { timeZone, day: "numeric", month: "short" });
}

// When an event happened, in the zone picked in the settings, else the device's own, which a browser that hides it gives as UTC
export function stamp(at) {
	const node = element("time", "at");
	if (!at) return node;
	const date = new Date(at * 1000);
	const zone = load(ZONE_KEY) || undefined;
	const day = (moment) => moment.toLocaleDateString(LOCALE, { timeZone: zone });
	/** @type {Intl.DateTimeFormatOptions} */
	const options = { timeZone: zone, hour: "2-digit", minute: "2-digit" };
	if (load(SECONDS_KEY) === "1") options.second = "2-digit";
	if (day(date) !== day(new Date())) Object.assign(options, { day: "numeric", month: "short" });
	node.textContent = date.toLocaleString(LOCALE, options);
	node.dateTime = date.toISOString();
	return node;
}
