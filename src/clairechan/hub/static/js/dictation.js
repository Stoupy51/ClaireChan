// @ts-check

// Dictation: the microphone's sound goes to the hub as it is heard, the words come back and show live in place of the
// message box, which gets them once the dictation is finished. A tap dictates hands free, a press held until released.

import { state } from "./state.js";
import { $, element, grow } from "./dom.js";
import { t } from "./i18n.js";
import { reloadIfIdle } from "./hub.js";
import { notice } from "./thread.js";
import { hush } from "./voice.js";

const HOLD_MS = 500;
const SHORTEST_CHUNKS = 4; // Of 100 ms each: less than a word is a press by mistake
const GHOST_MS = 400; // The lift of the finger also clicks what took the microphone's place
const RECONNECT_MS = 1000;
const FINAL_MS = 20_000;
const BARS = 200;

/**
 * @typedef {object} Take
 * @property {string} conversation
 * @property {number} pressed
 * @property {number} [released]
 * @property {ArrayBuffer[]} sound Everything heard, sent again over a new socket when the connection drops
 * @property {boolean} complete Whether no more sound is to come
 * @property {boolean} send Whether the message is sent once written
 * @property {string} heard
 * @property {AudioContext} audio
 * @property {MediaStream} [stream]
 * @property {AudioWorkletNode} [node]
 * @property {WebSocket} [socket]
 * @property {number} [deadline]
 */

/** @type {Take | null} */
let take = null;

/** @param {PointerEvent} event */
export async function startDictation(event) {
	event.preventDefault();
	if (take || event.button !== 0) return;
	// A browser keeps it silent until a gesture it accepts: the lift of a finger counts, its press does not
	const audio = new AudioContext();
	wake(audio);
	/** @type {Take} */
	const started = { conversation: state.current, pressed: performance.now(), sound: [], complete: false, send: false, heard: "", audio };
	take = started;
	hush();
	navigator.vibrate?.(30);
	$("composer").classList.add("dictating");
	$("dictation-wave").replaceChildren(element("span"));
	show("");
	connect(started);

	const release = new AbortController();
	for (const end of ["pointerup", "pointercancel"]) window.addEventListener(end, () => {
		release.abort();
		if (take !== started) return;
		started.released = performance.now();
		wake(audio);
		// A hold that heard nothing yet, its sound waiting for this very lift, stays a tap
		if (performance.now() - started.pressed > HOLD_MS && started.sound.length >= SHORTEST_CHUNKS) finishDictation();
	}, { signal: release.signal });

	try {
		await listen(started);
	} catch {
		if (take !== started) return;
		close(started);
		notice(t("micRefused"));
	}
}

// Refused only when the dictation is over before the sound starts
/** @param {AudioContext} audio */
const wake = (audio) => audio.resume().catch(() => {});

/** @param {Take} current */
async function listen(current) {
	const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
	if (take !== current) {
		stream.getTracks().forEach((track) => track.stop());
		return;
	}
	current.stream = stream;
	// A capturing page may play without a gesture, as WebKit has it
	wake(current.audio);
	await current.audio.audioWorklet.addModule("/static/js/worklet.js");
	if (take !== current) return;
	const node = current.node = new AudioWorkletNode(current.audio, "samples");
	node.port.onmessage = ({ data }) => (data ? hear(current, data) : completed(current));
	current.audio.createMediaStreamSource(stream).connect(node).connect(current.audio.destination);
}

/** @param {Take} current @param {Int16Array} chunk */
function hear(current, chunk) {
	current.sound.push(/** @type {ArrayBuffer} */ (chunk.buffer));
	if (current.socket?.readyState === WebSocket.OPEN) current.socket.send(chunk.buffer);

	const power = chunk.reduce((sum, value) => sum + (value / 32768) ** 2, 0) / chunk.length;
	const bar = element("i");
	bar.style.height = `${2 + 22 * Math.min(1, Math.max(0, Math.sqrt(Math.sqrt(power)) - 0.1) * 3)}px`;
	const wave = $("dictation-wave").firstElementChild;
	wave.append(bar);
	if (wave.children.length > BARS) wave.firstChild.remove();
	// The new bar pushes the others 4 px at once: slid back over the time a chunk lasts, they move on every frame
	wave.animate([{ transform: "translateX(4px)" }, { transform: "none" }], { duration: 100, composite: "add" });
}

/** @param {Take} current */
function completed(current) {
	current.complete = true;
	release(current);
	if (current.socket?.readyState === WebSocket.OPEN) current.socket.send("end");
}

/** @param {Take} current */
function connect(current) {
	const scheme = location.protocol === "https:" ? "wss" : "ws";
	const socket = current.socket = new WebSocket(`${scheme}://${location.host}/ws/dictate?token=${encodeURIComponent(state.token)}`);
	socket.onopen = () => {
		for (const chunk of current.sound) socket.send(chunk);
		if (current.complete) socket.send("end");
	};
	socket.onmessage = (message) => {
		const { text, final } = JSON.parse(message.data);
		if (final) return written(current, text);
		show(text);
	};
	socket.onclose = () => setTimeout(() => take === current && connect(current), RECONNECT_MS);
}

/** @param {{send?: boolean}} [options] */
export function finishDictation({ send = false } = {}) {
	const current = take;
	if (!current || $("composer").classList.contains("transcribing")) return;
	if (current.sound.length < SHORTEST_CHUNKS) return close(current);
	current.send = send;
	$("composer").classList.add("transcribing");
	current.deadline = setTimeout(() => {
		close(current);
		write(current.heard);
		notice(t("transcriptionFailed"));
	}, FINAL_MS);
	current.node.port.postMessage(null);
}

export function cancelDictation() {
	if (take) close(take);
}

// A button of the dictation, which the press that started it does not click
/** @param {() => void} act */
export const deliberate = (act) => () => {
	if (performance.now() - take?.released > GHOST_MS) act();
};

/** @param {Take} current @param {string} text */
function written(current, text) {
	const send = current.send && state.current === current.conversation;
	// Closed first: the message box, hidden until then, takes neither the cursor nor its height
	close(current);
	if (!text) return notice(t("heardNothing"));
	write(text);
	if (send) /** @type {HTMLFormElement} */ ($("composer")).requestSubmit();
}

/** @param {Take} current */
function release(current) {
	current.stream?.getTracks().forEach((track) => track.stop());
	if (current.audio.state !== "closed") current.audio.close();
}

/** @param {Take} current */
function close(current) {
	take = null;
	clearTimeout(current.deadline);
	release(current);
	current.socket.onclose = current.socket.onmessage = null;
	current.socket.close();
	$("composer").classList.remove("dictating", "transcribing");
	// Once the words are in the message box, which holds the reload back
	queueMicrotask(reloadIfIdle);
}

// What is being said, where it will go in the message, the words past as many as were shown fading in:
// one rewritten changes in place, as fading it in again would blink out all that follows it
/** @param {string} heard */
function show(heard) {
	const { before, after } = around(heard);
	const shown = take.heard ? take.heard.split(" ").length : 0;
	const kept = heard.split(" ").slice(0, shown).join(" ").length;
	take.heard = heard;
	const box = $("dictated");
	const written = before + heard + after ? [before + heard.slice(0, kept), element("span", "fresh", heard.slice(kept)), after] : [];
	box.replaceChildren(...written);
	box.scrollTop = box.scrollHeight;
}

// A dictation goes where the cursor is, between spaces, to be corrected and sent by hand
/** @param {string} heard */
function write(heard) {
	if (!heard) return;
	const text = /** @type {HTMLTextAreaElement} */ ($("text"));
	const { before, after } = around(heard);
	text.value = before + heard + after;
	text.setSelectionRange(before.length + heard.length, before.length + heard.length);
	text.focus();
	grow();
}

/** @param {string} heard */
function around(heard) {
	const { selectionStart: start, selectionEnd: end, value } = /** @type {HTMLTextAreaElement} */ ($("text"));
	const space = heard && start && !/\s/.test(value[start - 1]) ? " " : "";
	const trailing = heard && end < value.length && !/\s/.test(value[end]) ? " " : "";
	return { before: value.slice(0, start) + space, after: trailing + value.slice(end) };
}
