// @ts-check

import { CONTEXT_KEY, CURRENT_KEY, PLACES_KEY, PROTOCOL, save, state } from "./state.js";
import { applyAppearance, hubText, t } from "./i18n.js";
import { reloadIfIdle, renew } from "./hub.js";
import { notice, renderThread } from "./thread.js";
import { markWaiting } from "./waiting.js";
import { onLocated } from "./attachments.js";
import { onUsage, rememberLimits, renderUsage } from "./usage.js";
import { contextOpen, followContext, refreshContext, renderContext, renderGauge } from "./context.js";
import { $ } from "./dom.js";
import { signInStatus, machineName, renderRunners, setRunners } from "./machines.js";
import { confirmChildPrompt, isChild, loadHistory, open, renderAll, renderBar, renderChildren, renderList, settleDrafts } from "./conversations.js";
import { renderTools } from "./settings.js";
import { followMessages } from "./session-messages.js";
import { listen, say } from "./voice.js";
import { onHello, onMapChanged, onMaps } from "./maps/page.js";
import { followLive, onLiveHello } from "./live/page.js";
import { onDismissed } from "./live/model.js";
import { onWork, setWorks } from "./live/works.js";

/** @param {Protocol.ToClient.Message} message */
export function receive(message) {
	switch (message.kind) {
		case "hello":
			if (message.protocol !== PROTOCOL) {
				state.outdated = true;
				reloadIfIdle();
			}
			state.conversations = new Map(message.conversations.map((conversation) => [conversation.id, conversation]));
			setRunners(message.runners);
			state.machines = message.machines || {};
			state.accounts = { ...message.accounts, models: message.accounts.models || {} };
			for (const [name, limit] of Object.entries(message.limits || {})) rememberLimits(name, limit);
			state.voice = message.voice || "";
			state.speech = Boolean(message.speech);
			state.queues = message.queues || {};
			state.late = new Set(message.late || []);
			state.busy = new Set(message.busy || []);
			state.live = message.live || {};
			setWorks(message.works || {});
			state.matrix = message.matrix || null;
			applyAppearance(message.appearance);
			if (message.renew) renew();
			// The thread on screen stays until its history comes again, the others are fetched once opened
			state.loaded.clear();
			state.loading.clear();
			for (const id of state.events.keys()) if (id !== state.current) state.events.delete(id);
			if (state.current && !state.conversations.has(state.current)) state.current = "";
			listen();
			if (state.current) open(state.current);
			else renderAll();
			renderTools();
			onHello();
			onLiveHello();
			break;
		case "conversation": {
			followLive(message.id, message);
			const before = state.conversations.get(message.id);
			state.conversations.set(message.id, { ...before, ...message });
			if (message.rewritten) reread(message.id);
			if (message.child) {
				onChild(message, before);
				renderChildren();
			} else renderList();
			if (message.id === state.current && (!message.child || before?.child !== message.child)) renderBar();
			if (message.id === state.current && contextOpen() && before?.autocompact !== message.autocompact) renderContext();
			const promoted = before?.child && !message.child;
			if (message.id === state.current && (promoted || before?.resume_at !== message.resume_at)) renderThread();
			break;
		}
		case "queue":
			state.queues[message.conversation] = message.items;
			if (message.late) state.late.add(message.conversation);
			else if (state.late.delete(message.conversation)) state.keptWaiting.delete(message.conversation);
			if (message.conversation === state.current) renderThread();
			break;
		case "located":
			onLocated(message);
			break;
		case "takeover":
			if (message.conversation === state.current) notice(t("takeover", machineName(state.conversations.get(message.conversation)?.runner || ""), machineName(message.runner)));
			break;
		case "voice":
			state.voice = message.conversation || "";
			renderList();
			renderBar();
			break;
		case "deleted":
			followLive(message.conversation, message);
			state.conversations.delete(message.conversation);
			state.events.delete(message.conversation);
			state.earlier.delete(message.conversation);
			state.loaded.delete(message.conversation);
			state.loading.delete(message.conversation);
			if (message.conversation in state.contextChoice) {
				delete state.contextChoice[message.conversation];
				save(CONTEXT_KEY, JSON.stringify(state.contextChoice));
			}
			if (state.current === message.conversation) open("");
			else renderList();
			break;
		case "sign_in_status":
			signInStatus(message);
			break;
		case "accounts":
			if (message.preferred !== state.accounts.preferred) state.draft = { model: "", effort: "" };
			state.accounts = message;
			renderRunners();
			renderUsage();
			renderBar();
			break;
		case "machines":
			state.machines = message.machines;
			renderAll();
			break;
		case "matrix":
			state.matrix = message.matrix;
			renderTools();
			break;
		case "appearance":
			applyAppearance(message.appearance);
			renderAll();
			break;
		case "runners":
			setRunners(message.runners);
			renderRunners();
			renderTools();
			renderBar();
			if (!state.current) renderThread();
			break;
		case "event":
			onEvent(message);
			break;
		case "usage": {
			onUsage(message);
			// A turn's end tells the tokens its context holds, not the window a measure gave
			const known = state.contexts[message.conversation];
			if (known) state.contexts[message.conversation] = { ...known, used: message.context };
			if (message.conversation === state.current) {
				renderGauge();
				followContext();
			}
			break;
		}
		case "context": {
			const shown = state.contexts[message.conversation]?.model;
			state.contexts[message.conversation] = message;
			if (message.conversation === state.current && contextOpen()) renderContext();
			if (message.conversation === state.current) renderGauge();
			if (message.conversation === state.current && shown !== message.model) renderBar();
			break;
		}
		case "maps":
			onMaps(message);
			break;
		case "map_changed":
			onMapChanged(message);
			break;
		case "work":
			onWork(message);
			break;
		case "dismissed":
			onDismissed(message);
			break;
		case "error":
			state.childDrafts.get(message.conversation)?.shift();
			if (message.conversation) state.busy.delete(message.conversation);
			reopenAsks(message.conversation);
			renderThread();
			if (!message.conversation || message.conversation === state.current) notice(hubText(message.text));
			break;
		default: {
			/** @type {never} */
			const unhandled = message;
			return unhandled;
		}
	}
}

// The answers a machine did not take: the requests that still wait show their buttons again
function reopenAsks(id) {
	for (const key of state.answered) if (key.startsWith(`${id}/`)) state.answered.delete(key);
}

// The history the hub rewrote, of a child or by the undo of a clear, is read again: its events as they come do not tell it
function reread(id) {
	if (!state.loaded.has(id) && !state.loading.has(id)) return;
	state.loaded.delete(id);
	state.loading.delete(id);
	if (id === state.current) loadHistory(id);
	else state.events.delete(id);
}

/**
 * @param {Protocol.ToClient.Changed} message
 * @param {Protocol.ToClient.Listed} [before]
 */
function onChild(message, before) {
	if (message.child !== "running") state.busy.delete(message.id);
	const ended = before?.child === "running" && message.child !== "running";
	if (ended) settleDrafts(message.id);
	if (ended && message.id !== state.current) state.unread.add(message.id);
	if (message.id === state.current && before?.child !== message.child) renderThread();
}

function onEvent({ conversation: id, event }) {
	followLive(id, event);
	if (event.kind === "prompt" && !state.current && (event.text ?? "") === state.pending) {
		state.current = id;
		save(CURRENT_KEY, id);
		state.pending = null;
		state.loaded.add(id);
		listen();
		// The panel still shows the conversation that was open before this one
		if (contextOpen()) refreshContext();
	}
	if (event.kind === "limits") {
		rememberLimits(event.account || "", event);
		renderUsage();
		return;
	}
	// Shown as the line of progress ticks, but for the prompts it says were not read
	if (event.kind === "live") {
		state.live[id] = event;
		if (id === state.current) markWaiting();
		return;
	}
	if (event.kind === "prompt" && state.live[id]) state.live[id] = { ...state.live[id], tokens: 0 };
	if (event.kind === "place") {
		state.places[id] = { cwd: event.cwd || "", branch: event.branch || "", model: event.model || "", effort: event.effort || "" };
		save(PLACES_KEY, JSON.stringify(state.places));
		if (id === state.current) renderBar();
		return;
	}
	if (event.kind === "cleared") {
		delete state.contexts[id];
		if (id === state.current && contextOpen()) renderContext();
		if (id === state.current) renderGauge();
	}
	followMessages(id, event);
	const busy = state.busy.has(id);
	// Not on a `thought`: read in the transcript, the last one of a turn may come after its reply
	if (["prompt", "said", "tool"].includes(event.kind)) state.busy.add(id);
	if (["reply", "failed", "died"].includes(event.kind)) state.busy.delete(id);
	if (["said", "tool", "failed"].includes(event.kind)) settleDrafts(id);
	if (event.kind === "failed") reopenAsks(id);
	if (state.loaded.has(id)) {
		confirmChildPrompt(id, event);
		if (!state.events.has(id)) state.events.set(id, []);
		state.events.get(id).push(event);
	} else state.loading.get(id)?.push(event);
	const active = id === state.current;
	const replied = event.kind === "reply" && Boolean(event.text);
	const toRead = replied || ["asked", "failed"].includes(event.kind);
	if (active) {
		renderThread(event.kind !== "expired");
		if (replied && !isChild(id)) say(id, event);
		if (toRead && !state.stick) $("jump").classList.add("new");
	} else if (toRead) {
		state.unread.add(id);
		renderList();
		return;
	}
	if (busy !== state.busy.has(id) || event.kind === "prompt") {
		renderList();
		if (active) renderBar();
	}
}
