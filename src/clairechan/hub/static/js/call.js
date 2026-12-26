// @ts-check

// A voice call with the session of a conversation: the microphone goes to the hub without a gap, muted or not, as that sound
// is the clock of the call, and the hub sends the lines she says, played one after the other. It cuts them off itself.

import { state } from "./state.js";
import { $ } from "./dom.js";
import { LANG, hubText, t } from "./i18n.js";
import { reloadIfIdle } from "./hub.js";
import { notice } from "./thread.js";
import { hush } from "./voice.js";
import { open, title } from "./conversations.js";

const RECONNECT_MS = 1000;
const DUCKED = 0.2;
const HUNG_UP = 1000;
/** What ends a call for good, by the code the hub closes it with
 * @type {Record<number, string>} */
const OVER = { [HUNG_UP]: "", 4401: "tokenRefused", 4404: "callUnavailable", 4409: "callTaken" };

/**
 * @typedef {{kind: "ready" | "hush"} | {kind: "heard" | "failed", text: string} | {kind: "said", text: string, rate: number}
 * 	| {kind: "duck", on: boolean}} Told What the hub tells of the call, the sound of a line following its `said`
 */

/**
 * @typedef {object} Line A line of hers on its way to the speaker
 * @property {string} text
 * @property {number} start When it plays, on the clock of the audio
 * @property {AudioBufferSourceNode} source
 */

/**
 * @typedef {object} Call
 * @property {string} conversation
 * @property {number} began
 * @property {AudioContext} audio
 * @property {GainNode} speaker
 * @property {AnalyserNode} level What the microphone hears and what she says, for the light of the bar
 * @property {Line[]} lines
 * @property {number} free When her last line ends, on the clock of the audio
 * @property {"callConnecting" | "callListening" | "callThinking"} step What goes on while she says nothing
 * @property {boolean} muted
 * @property {WebSocket} [socket]
 * @property {{text: string, rate: number}} [said] The line whose sound comes next
 * @property {MediaStream} [stream]
 * @property {WakeLockSentinel} [awake]
 */

/** @type {Call | null} */
let call = null;

export function wireCall() {
	$("call").onclick = () => (call?.conversation === state.current ? hangUp() : start());
	$("call-end").onclick = hangUp;
	$("call-mute").onclick = mute;
	$("call-with").onclick = () => open(call.conversation);
	document.addEventListener("visibilitychange", () => {
		if (document.hidden || !call) return;
		call.audio.resume().catch(() => {});
		keepAwake(call);
	});
}

async function start() {
	hangUp();
	hush();
	// Made in the press itself, without which a browser keeps it silent
	const audio = new AudioContext();
	const speaker = new GainNode(audio);
	const level = new AnalyserNode(audio, { fftSize: 512 });
	speaker.connect(audio.destination);
	speaker.connect(level);
	/** @type {Call} */
	const started = {
		conversation: state.current, began: Date.now(), audio, speaker, level, lines: [], free: 0, step: "callConnecting", muted: false,
	};
	call = started;
	state.calling = started.conversation;
	$("call-line").textContent = "";
	shown();
	audio.resume().catch(() => {});
	keepAwake(started);

	try {
		await listen(started);
	} catch {
		if (call !== started) return;
		end();
		notice(t("micRefused"));
		return;
	}
	if (call === started) connect(started, false);
}

/** @param {Call} current */
async function listen(current) {
	// iOS cancels her voice out of the microphone in this mode only
	if (navigator.audioSession) navigator.audioSession.type = "play-and-record";
	const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
	if (call !== current) {
		stream.getTracks().forEach((track) => track.stop());
		return;
	}
	current.stream = stream;
	await current.audio.audioWorklet.addModule("/static/js/worklet.js");
	if (call !== current) return;
	const samples = new AudioWorkletNode(current.audio, "samples");
	samples.port.onmessage = ({ data }) => {
		if (current.step !== "callConnecting") current.socket.send(data.buffer);
	};
	const microphone = current.audio.createMediaStreamSource(stream);
	microphone.connect(current.level);
	microphone.connect(samples).connect(current.audio.destination);
	silence(current);
}

/** @param {Call} current @param {boolean} resumed */
function connect(current, resumed) {
	const scheme = location.protocol === "https:" ? "wss" : "ws";
	const query = new URLSearchParams({ token: state.token, conversation: current.conversation, language: LANG, resumed: String(resumed) });
	const socket = current.socket = new WebSocket(`${scheme}://${location.host}/ws/call?${query}`);
	socket.binaryType = "arraybuffer";
	socket.onmessage = ({ data }) => (typeof data === "string" ? told(current, JSON.parse(data)) : play(current, data));
	socket.onclose = ({ code }) => {
		if (code in OVER) {
			end();
			if (OVER[code]) notice(t(OVER[code]));
			return;
		}
		current.step = "callConnecting";
		drop(current);
		setTimeout(() => call === current && connect(current, true), RECONNECT_MS);
	};
}

/** @param {Call} current @param {Told} message */
function told(current, message) {
	switch (message.kind) {
		case "ready":
			current.step = "callListening";
			break;
		case "heard":
			current.step = "callThinking";
			caption(message.text, true);
			break;
		case "said":
			current.said = message;
			break;
		case "duck":
			current.speaker.gain.setTargetAtTime(message.on ? DUCKED : 1, current.audio.currentTime, 0.03);
			break;
		case "hush":
			drop(current);
			break;
		case "failed":
			notice(t("failed", hubText(message.text)));
	}
}

/** @param {Call} current @param {ArrayBuffer} data */
function play(current, data) {
	const samples = new Int16Array(data);
	const sound = current.audio.createBuffer(1, samples.length, current.said.rate);
	sound.getChannelData(0).set(Float32Array.from(samples, (sample) => sample / 32768));
	const source = new AudioBufferSourceNode(current.audio, { buffer: sound });
	source.connect(current.speaker);

	const line = { text: current.said.text, start: Math.max(current.audio.currentTime, current.free), source };
	current.lines.push(line);
	current.free = line.start + sound.duration;
	current.step = "callListening";
	source.onended = () => { current.lines = current.lines.filter((each) => each !== line); };
	source.start(line.start);
}

// What is left of her lines is not said
/** @param {Call} current */
function drop(current) {
	for (const { source } of current.lines) source.stop();
	current.lines = [];
	current.free = 0;
	current.speaker.gain.setTargetAtTime(1, current.audio.currentTime, 0.03);
}

function mute() {
	call.muted = !call.muted;
	silence(call);
}

// A muted microphone goes on giving a silence, which the hub counts the time by
/** @param {Call} current */
function silence(current) {
	for (const track of current.stream?.getTracks() || []) track.enabled = !current.muted;
	$("call-mute").setAttribute("aria-pressed", String(current.muted));
	$("call-mute").title = $("call-mute").ariaLabel = t(current.muted ? "callUnmute" : "callMute");
}

/** @param {Call} current */
function keepAwake(current) {
	navigator.wakeLock?.request("screen").then((lock) => {
		if (call === current) current.awake = lock;
		else lock.release();
	}).catch(() => {});
}

function hangUp() {
	if (!call) return;
	const { socket } = call;
	if (socket) {
		socket.onclose = socket.onmessage = null;
		socket.close(HUNG_UP);
	}
	end();
}

function end() {
	const { audio, stream, awake } = call;
	call = null;
	state.calling = "";
	stream?.getTracks().forEach((track) => track.stop());
	audio.close();
	awake?.release();
	if (navigator.audioSession) navigator.audioSession.type = "auto";
	shown();
	reloadIfIdle();
}

function shown() {
	$("call-bar").hidden = !call;
	$("composer").classList.toggle("calling", Boolean(call));
	renderCall();
	if (call) requestAnimationFrame(draw);
}

// The button of the conversation's bar, which hangs up in the conversation of the call
export function renderCall() {
	const here = !state.page && Boolean(state.calling) && state.calling === state.current;
	$("call").setAttribute("aria-pressed", String(here));
	$("call").title = $("call").ariaLabel = t(here ? "hangUp" : "call");
	$("call-with").hidden = !state.calling || here;
	$("call-with").textContent = title(state.conversations.get(state.calling));
}

// The state, the time, the line being said and the light, which follow the sound frame by frame
function draw() {
	if (!call) return;
	const now = call.audio.currentTime;
	const line = call.lines.find(({ start }) => start <= now);
	if (line) caption(line.text, false);
	write("call-state", t(line ? "callSpeaking" : call.muted && call.step !== "callConnecting" ? "callMuted" : call.step));
	const seconds = Math.floor((Date.now() - call.began) / 1000);
	write("call-time", duration(seconds));

	const wave = new Float32Array(call.level.fftSize);
	call.level.getFloatTimeDomainData(wave);
	const loud = Math.sqrt(wave.reduce((sum, value) => sum + value * value, 0) / wave.length);
	const light = $("call-light");
	light.classList.toggle("hers", Boolean(line));
	light.style.setProperty("--loud", String(Math.min(1, loud * 6)));
	requestAnimationFrame(draw);
}

/** @param {string} text @param {boolean} mine */
function caption(text, mine) {
	write("call-line", text);
	$("call-line").classList.toggle("mine", mine);
}

/** @param {string} id @param {string} text */
function write(id, text) {
	if ($(id).textContent !== text) $(id).textContent = text;
}

/** How long a call lasted, as "1:05"
 * @param {number} seconds */
export const duration = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
