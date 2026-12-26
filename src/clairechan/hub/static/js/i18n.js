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
	"The machine did not answer.": "machineSilent",
	"A picture could not be read.": "pictureUnreadable",
	"It runs a turn: move it once done.": "turnRunning",
	"It runs a turn: clear it once done.": "turnRunningClear",
	"Its machine is out of reach: clear it once back.": "awayClear",
	"Its machine is out of reach: undo once back.": "awayUnclear",
	"No such video on that machine.": "noSuchVideo",
	"That machine runs an older version, which updates once it is idle.": "machineOutdated",
	"Only a conversation that ran a turn on a Claude account becomes a sister session.": "sisterNeedsClaude",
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

function clocks() {
	const timeZone = load(ZONE_KEY) || undefined;
	/** @type {Intl.DateTimeFormatOptions} */
	const short = { timeZone, hour: "2-digit", minute: "2-digit" };
	const time = new Intl.DateTimeFormat(LOCALE, short);
	if (load(SECONDS_KEY) === "1") short.second = "2-digit";
	/** @type {Intl.DateTimeFormatOptions} */
	const date = { timeZone, day: "numeric", month: "short" };
	return {
		day: new Intl.DateTimeFormat(LOCALE, { timeZone }), date: new Intl.DateTimeFormat(LOCALE, date), time,
		today: new Intl.DateTimeFormat(LOCALE, short), earlier: new Intl.DateTimeFormat(LOCALE, { ...short, ...date }),
	};
}

let clock = clocks();
export function resetClocks() {
	clock = clocks();
}

function today(date) {
	return clock.day.format(date) === clock.day.format();
}

export function when(seconds) {
	const date = new Date(seconds * 1000);
	return (today(date) ? clock.time : clock.date).format(date);
}

// The day of a moment in the chosen time zone, as the drawer heads its conversations
export function dayName(seconds) {
	const date = new Date(seconds * 1000);
	if (today(date)) return t("today");
	return clock.day.format(date) === clock.day.format(Date.now() - 86_400_000) ? t("yesterday") : clock.date.format(date);
}

const ELAPSED = new Intl.RelativeTimeFormat(LANG);
/** @type {[Intl.RelativeTimeFormatUnit, number][]} */
const UNITS = [["year", 525_600], ["month", 43_800], ["day", 1440], ["hour", 60], ["minute", 1]];

/** How long ago a moment was, in the largest unit it fills, as "3 hours ago". */
export function ago(seconds) {
	const minutes = Math.max(1, Math.floor((Date.now() / 1000 - seconds) / 60));
	const [unit, length] = UNITS.find(([, length]) => minutes >= length);
	return ELAPSED.format(-Math.floor(minutes / length), unit);
}

/** The time of a moment in the chosen time zone, with its day when it is not today. */
export function moment(seconds) {
	const date = new Date(seconds * 1000);
	return (today(date) ? clock.today : clock.earlier).format(date);
}

export function stamp(at) {
	const node = element("time", "at");
	if (!at) return node;
	node.textContent = moment(at);
	node.dateTime = new Date(at * 1000).toISOString();
	return node;
}
