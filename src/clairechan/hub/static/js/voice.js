// @ts-check

import { state } from "./state.js";
import { $, grow } from "./dom.js";
import { LOCALE, t } from "./i18n.js";
import { api, send } from "./hub.js";
import { notice } from "./thread.js";

const MIN_RECORDING_MS = 400;

// Her voice: the hub's Japanese sound of a reply when it has a voice, else the phone's own voice reading the reply

const voice = new Audio();

const speaking = () => /** @type {HTMLInputElement} */ ($("speak")).checked;

// The conversation whose replies the hub readies the sound of, as soon as they come
export function listen() {
	send({ kind: "speak", conversation: speaking() ? state.current : "" });
}

// A phone plays a sound only after a touch has played one: a short silence played on the first touch lets later replies play
export function unlockVoice() {
	const samples = 800;
	const wav = new DataView(new ArrayBuffer(44 + samples * 2));
	const text = (at, value) => [...value].forEach((letter, index) => wav.setUint8(at + index, letter.charCodeAt(0)));
	text(0, "RIFF");
	wav.setUint32(4, 36 + samples * 2, true);
	text(8, "WAVEfmt ");
	wav.setUint32(16, 16, true);
	wav.setUint16(20, 1, true);
	wav.setUint16(22, 1, true);
	wav.setUint32(24, 8000, true);
	wav.setUint32(28, 16000, true);
	wav.setUint16(32, 2, true);
	wav.setUint16(34, 16, true);
	text(36, "data");
	wav.setUint32(40, samples * 2, true);
	return play(new Blob([wav], { type: "audio/wav" }));
}

function play(sound) {
	if (voice.src) URL.revokeObjectURL(voice.src);
	voice.src = URL.createObjectURL(sound);
	return voice.play();
}

export async function say(conversation, event) {
	if (!speaking()) return;
	const turn = ++state.said;
	voice.pause();
	if ("speechSynthesis" in window) speechSynthesis.cancel();
	if (state.speech) {
		try {
			const url = `/api/conversations/${encodeURIComponent(conversation)}/events/${event.id}/voice`;
			const response = await api(url);
			if (turn !== state.said) return;
			await play(await response.blob());
			return;
		} catch {
			if (turn !== state.said) return;
		}
	}
	readAloud(event.text);
}

function readAloud(text) {
	if (!("speechSynthesis" in window)) return;
	const utterance = new SpeechSynthesisUtterance(text.replace(/```[\s\S]*?```/g, "").slice(0, 600));
	utterance.lang = LOCALE;
	speechSynthesis.speak(utterance);
}

const recording = { recorder: null, stream: null, chunks: [], started: 0 };

export async function startRecording(event) {
	event.preventDefault();
	if (recording.recorder) return;
	try {
		recording.stream = recording.stream || await navigator.mediaDevices.getUserMedia({ audio: true });
	} catch {
		notice(t("micRefused"));
		return;
	}
	recording.chunks = [];
	recording.recorder = new MediaRecorder(recording.stream);
	recording.recorder.ondataavailable = (data) => recording.chunks.push(data.data);
	recording.recorder.onstop = transcribe;
	recording.started = Date.now();
	recording.recorder.start();
	$("mic").classList.add("recording");
	navigator.vibrate?.(30);
}

export function stopRecording() {
	if (!recording.recorder) return;
	recording.recorder.stop();
	$("mic").classList.remove("recording");
}

async function transcribe() {
	const recorder = recording.recorder;
	recording.recorder = null;
	if (Date.now() - recording.started < MIN_RECORDING_MS) return;
	const audio = new Blob(recording.chunks, { type: recorder.mimeType || "audio/webm" });
	$("mic").classList.add("working");
	try {
		const response = await api("/api/transcribe", { method: "POST", headers: { "Content-Type": audio.type }, body: audio });
		const heard = (await response.json()).text;
		if (heard) write(heard);
		else notice(t("heardNothing"));
	} catch {
		notice(t("transcriptionFailed"));
	} finally {
		$("mic").classList.remove("working");
	}
}

// A dictation goes where the cursor is, between spaces, to be corrected and sent by hand
function write(heard) {
	/** @type {HTMLTextAreaElement} */
	const text = $("text");
	const { selectionStart: start, selectionEnd: end, value } = text;
	const before = start && !/\s/.test(value[start - 1]) ? " " : "";
	const after = end < value.length && !/\s/.test(value[end]) ? " " : "";
	text.setRangeText(before + heard + after, start, end, "end");
	text.focus();
	grow();
}
