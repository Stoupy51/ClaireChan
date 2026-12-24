// @ts-check

// Claire's PWA: her conversations on the hub, a thread per conversation, dictation transcribed by the hub

import { CURRENT_KEY, MEASURE_KEY, PLACES_KEY, SECONDS_KEY, SPEAK_KEY, TOKEN_KEY, load, save, state } from "./state.js";
import { $, PHONE, closeDrawer, grow, onSwipe } from "./dom.js";
import { resetClocks, t, translatePage } from "./i18n.js";
import { connect, reloadIfIdle, send, signOut } from "./hub.js";
import { notice, renderThread, showJump, toBottom } from "./thread.js";
import { attach, dropped, wireViewer } from "./attachments.js";
import { showConsumption } from "./usage.js";
import { ROOMY, contextOpen, placeContext, refreshContext, toggleContext } from "./context.js";
import { open, prompt, remove, rename, renderAll, search, showPage } from "./conversations.js";
import { languagePicker, showSettings, showSubscription, subscribe, unsubscribe, zonePicker } from "./settings.js";
import { wireBackdrop } from "./dialog.js";
import { showMessages } from "./session-messages.js";
import { showTasks } from "./tasks.js";
import { listen, unlockVoice } from "./voice.js";
import { cancelDictation, deliberate, finishDictation, startDictation } from "./dictation.js";
import { showMaps, wireMaps } from "./maps/page.js";
import { showLive, wireLive } from "./live/page.js";
import { wireBack } from "./back.js";

const UPDATE_CHECK_MS = 5 * 60 * 1000;
const CHILD_HEIGHT = "claire.childHeight";

function swipeRight() {
	if (!PHONE.matches || $("drawer").classList.contains("open")) return;
	if (state.page === "maps") $($("map-versions").hidden ? "map-back" : "map-history").click();
	else if (state.page) showPage("");
}

function swipeLeft() {
	if (PHONE.matches && state.page === "maps" && !$("map-area").hidden && $("map-versions").hidden) $("map-history").click();
}

/**
 * The drawer or the context panel, which a swipe on the conversation moves with the finger
 * @param {number} direction
 * @returns {import("./dom.js").Drag | null}
 */
function swipedPanel(direction) {
	if (!PHONE.matches) return null;
	const settle = (/** @type {boolean} */ shown) => (shown ? $("menu").click() : closeDrawer());
	const drawer = { panel: $("drawer"), shade: $("scrim"), settle };
	if ($("drawer").classList.contains("open")) return direction < 0 ? { ...drawer, opening: false } : null;
	if (state.page) return null;

	const context = { panel: $("context"), settle: (/** @type {boolean} */ shown) => { if (contextOpen() !== shown) toggleContext(); } };
	if (!$("context").hidden) return direction > 0 ? { ...context, opening: false } : null;
	if (direction > 0) {
		$("scrim").classList.add("open");
		return { ...drawer, opening: true };
	}
	if ($("toggle-context").hidden) return null;
	toggleContext();
	return { ...context, opening: true };
}

function wire() {
	translatePage();
	const thread = $("thread");
	thread.onscroll = () => {
		state.stick = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 80;
		showJump();
	};
	$("jump").onclick = toBottom;
	thread.addEventListener("load", () => state.stick && toBottom(), true);
	new ResizeObserver(() => state.stick && toBottom()).observe(thread);
	$("stop").onclick = () => send({ kind: "stop", conversation: state.current });
	wireViewer();
	wireBackdrop();
	$("menu").onclick = () => {
		$("drawer").classList.add("open");
		$("scrim").classList.add("open");
	};
	$("scrim").onclick = closeDrawer;
	onSwipe(document.querySelector(".app"), { right: swipeRight, left: swipeLeft, drag: swipedPanel });
	$("new").onclick = () => open("");
	$("search").oninput = search;

	const children = $("children");
	const grip = $("child-grip");
	children.style.setProperty("--child-height", load(CHILD_HEIGHT));
	grip.onpointerdown = (event) => {
		if (event.button !== 0 || !event.isPrimary) return;
		grip.setPointerCapture(event.pointerId);
		const bottom = event.clientY + children.offsetHeight;
		grip.onpointermove = (move) => children.style.setProperty("--child-height", `${Math.max(0, bottom - move.clientY)}px`);
	};
	grip.onlostpointercapture = () => {
		grip.onpointermove = null;
		save(CHILD_HEIGHT, `${children.offsetHeight}px`);
	};

	$("tasks").onclick = () => showTasks(state.current);
	$("session-messages").onclick = () => showMessages(state.current);
	$("promote").onclick = () => send({ kind: "promote", conversation: state.current }) || notice(t("noConnection"));
	$("rename").onclick = () => rename(state.conversations.get(state.current));
	$("listen").onclick = () => send({ kind: "voice", conversation: state.voice === state.current ? "" : state.current });
	$("delete").onclick = () => remove(state.conversations.get(state.current));
	$("more").onclick = (event) => {
		event.stopPropagation();
		$("more").setAttribute("aria-expanded", String($("more-menu").classList.toggle("open")));
	};
	document.addEventListener("click", () => {
		$("more-menu").classList.remove("open");
		$("more").setAttribute("aria-expanded", "false");
	});
	$("forget").onclick = signOut;
	zonePicker();
	languagePicker();
	// A line of text holds about 1.04 characters per ch, the width of a "0"; left empty, the stylesheet's 85 stand
	const setMeasure = (characters) => document.documentElement.style.setProperty("--measure", characters ? `${characters / 1.04}ch` : "");
	/** @type {HTMLInputElement} */
	const measure = $("measure");
	measure.value = load(MEASURE_KEY);
	setMeasure(Number(measure.value));
	measure.onchange = () => {
		save(MEASURE_KEY, measure.value);
		setMeasure(Number(measure.value));
	};
	/** @type {HTMLInputElement} */
	const seconds = $("seconds");
	seconds.checked = load(SECONDS_KEY) === "1";
	seconds.onchange = () => {
		save(SECONDS_KEY, seconds.checked ? "1" : "");
		resetClocks();
		renderThread();
	};
	$("hub-address").textContent = location.host;
	$("reload").onclick = () => location.reload();
	$("open-settings").onclick = () => showSettings(true);
	$("close-settings").onclick = () => showSettings(false);
	$("open-consumption").onclick = showConsumption;
	$("close-consumption").onclick = () => showPage("");
	$("toggle-context").onclick = toggleContext;
	$("close-context").onclick = toggleContext;
	ROOMY.addEventListener("change", () => {
		placeContext();
		if (contextOpen()) refreshContext();
	});
	$("open-maps").onclick = showMaps;
	wireMaps();
	$("open-live").onclick = () => showLive();
	wireLive();
	wireBack();
	const views = { "": () => showPage(""), maps: showMaps, live: () => showLive(), consumption: showConsumption, settings: () => showSettings(true) };
	for (const button of $("views").querySelectorAll("button")) button.onclick = views[button.dataset.view];
	/** @type {HTMLSelectElement} */
	const span = $("usage-span");
	for (const option of span.options) option.textContent = t("lastDays", option.value);
	span.onchange = showConsumption;
	/** @type {HTMLInputElement} */
	const speak = $("speak");
	speak.checked = load(SPEAK_KEY) === "1";
	speak.onchange = () => {
		save(SPEAK_KEY, speak.checked ? "1" : "");
		listen();
		if (speak.checked) unlockVoice().catch(() => {});
	};
	document.addEventListener("pointerdown", () => speak.checked && unlockVoice().catch(() => {}), { once: true });
	/** @type {HTMLInputElement} */
	const notify = $("notify");
	notify.onchange = () => (notify.checked ? subscribe() : unsubscribe());
	/** @type {HTMLTextAreaElement} */
	const text = $("text");
	/** @type {HTMLFormElement} */
	const composer = $("composer");
	text.oninput = grow;
	text.onkeydown = (event) => {
		if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
			event.preventDefault();
			composer.requestSubmit();
		}
	};
	composer.onsubmit = (event) => {
		event.preventDefault();
		if (prompt(text.value)) {
			text.value = "";
			grow();
			reloadIfIdle();
		}
	};
	/** @type {HTMLInputElement} */
	const file = $("file");
	$("attach").onclick = () => file.click();
	file.onchange = () => {
		attach([...file.files]);
		file.value = "";
	};
	document.addEventListener("paste", (event) => {
		// A page that took the place of the conversation keeps what is pasted on it, as a map gives it to its idea
		if (state.page) return;
		const files = [...(event.clipboardData?.files || [])].filter((file) => file.type.startsWith("image/"));
		if (files.length) {
			event.preventDefault();
			attach(files);
		}
	});
	const main = document.querySelector("main");
	main.addEventListener("dragover", (event) => {
		event.preventDefault();
		main.classList.add("dropping");
	});
	main.addEventListener("dragleave", () => main.classList.remove("dropping"));
	main.addEventListener("drop", (event) => {
		event.preventDefault();
		main.classList.remove("dropping");
		dropped(event.dataTransfer);
	});
	const mic = $("mic");
	mic.addEventListener("pointerdown", startDictation);
	mic.addEventListener("contextmenu", (event) => event.preventDefault());
	$("dictation-cancel").onclick = deliberate(cancelDictation);
	$("dictation-finish").onclick = deliberate(finishDictation);
	$("dictation-send").onclick = deliberate(() => finishDictation({ send: true }));
	document.addEventListener("keydown", (event) => { if (event.key === "Escape") cancelDictation(); });
	/** @type {HTMLInputElement} */
	const token = $("token");
	$("pairing-form").onsubmit = () => {
		state.token = token.value.trim();
		save(TOKEN_KEY, state.token);
		connect();
	};
}

export function start() {
	wire();
	// A pairing QR code opens the page with the token after the #, which never reaches the server: kept, then taken out of the address.
	// A notification opens it with its conversation there.
	const fromLink = new URLSearchParams(location.hash.slice(1)).get("token");
	const fromNotification = new URLSearchParams(location.hash.slice(1)).get("conversation");
	if (fromNotification) {
		save(CURRENT_KEY, fromNotification);
		window.history.replaceState(null, "", location.pathname);
	}
	if (fromLink) {
		save(TOKEN_KEY, fromLink);
		window.history.replaceState(null, "", location.pathname);
	}
	state.token = fromLink || load(TOKEN_KEY);
	state.current = load(CURRENT_KEY);
	state.places = JSON.parse(load(PLACES_KEY) || "{}");
	renderAll();
	if (state.token) connect();
	else /** @type {HTMLDialogElement} */ ($("pairing")).showModal();
	watchVersion();
	showSubscription();
}

// A new version of the page takes over by itself: the hub serves a new service worker, which takes control at once,
// and the page reloads then, or once the composer is empty so that nothing typed is lost
function watchVersion() {
	if (!("serviceWorker" in navigator)) return;
	// The first service worker of a first visit takes control of a page that is already its version
	let controlled = Boolean(navigator.serviceWorker.controller);
	navigator.serviceWorker.register("/sw.js").then((registration) => {
		const check = () => registration.update().catch(() => {});
		setInterval(check, UPDATE_CHECK_MS);
		document.addEventListener("visibilitychange", () => { if (!document.hidden) check(); });
	}).catch(() => {});
	navigator.serviceWorker.addEventListener("message", (event) => {
		if (event.data?.kind === "open" && event.data.conversation) open(event.data.conversation);
	});
	navigator.serviceWorker.addEventListener("controllerchange", () => {
		if (!controlled) {
			controlled = true;
			return;
		}
		state.outdated = true;
		reloadIfIdle();
	});
}

start();
