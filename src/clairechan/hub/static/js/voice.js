// @ts-check

import { state } from "./state.js";
import { $ } from "./dom.js";
import { LOCALE } from "./i18n.js";
import { api, send } from "./hub.js";
import { CODE_BLOCK } from "./markdown.js";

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

// Stops the reply being said or on its way, so that the microphone hears the user alone
export function hush() {
	state.said++;
	voice.pause();
	if ("speechSynthesis" in window) speechSynthesis.cancel();
}

export async function say(conversation, event) {
	if (!speaking() || state.calling || $("composer").classList.contains("dictating")) return;
	hush();
	const turn = state.said;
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
	const utterance = new SpeechSynthesisUtterance(text.replace(CODE_BLOCK, "").slice(0, 600));
	utterance.lang = LOCALE;
	speechSynthesis.speak(utterance);
}
