// @ts-check

import { $, PHONE, closeDrawer } from "./dom.js";
import { showPage } from "./conversations.js";

// Android's back button closes what covers the conversation of a phone before it leaves the app.
// A dialog and a popover close on it by themselves

/** @type {[string, () => void][]} What can cover the conversation, the topmost first, each with what closes it */
const LAYERS = [
	["#more-menu.open", () => $("more").click()],
	["#drawer.open", closeDrawer],
	["#context:not([hidden])", () => $("close-context").click()],
	["#maps:not([hidden]) #map-style:not([hidden])", () => { $("map-style").hidden = true; }],
	["#maps:not([hidden]) #map-hint:not([hidden])", () => $("map-hint-end").click()],
	["#maps:not([hidden]) #map-slides:not([hidden])", () => $("map-slide-end").click()],
	["#maps:not([hidden]) #map-versions:not([hidden])", () => $("map-history").click()],
	["#maps:not([hidden]) #map-outline:not([hidden])", () => $("map-outline-close").click()],
	["body.map-focus #maps:not([hidden])", () => $("map-unfocus").click()],
	["#maps:not([hidden]) #map-area:not([hidden])", () => $("map-back").click()],
	["#live:not([hidden]) #live-panel:not([hidden])", () => $("live-panel").querySelector("button").click()],
	["#settings:not([hidden]), #consumption:not([hidden]), #maps:not([hidden]), #live:not([hidden])", () => showPage("")],
];

export function wireBack() {
	if (!("CloseWatcher" in window)) return;
	/** @type {CloseWatcher | null} */
	let watcher = null;
	const topmost = () => (PHONE.matches ? LAYERS.find(([selector]) => document.querySelector(selector)) : undefined);
	// One watcher while something covers the screen: the next one, made as this one closes, needs no tap of the user
	const watch = () => {
		if (!topmost()) {
			watcher?.destroy();
			watcher = null;
		} else if (!watcher) {
			watcher = new CloseWatcher();
			watcher.onclose = () => {
				watcher = null;
				topmost()?.[1]();
			};
		}
	};
	new MutationObserver(watch).observe(document.body, { subtree: true, attributeFilter: ["class", "hidden"] });
}

