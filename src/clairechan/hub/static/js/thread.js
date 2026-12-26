// @ts-check

import { state, unfolded } from "./state.js";
import { $, element } from "./dom.js";
import { confirmAction } from "./dialog.js";
import { wireMessageMenu } from "./message-menu.js";
import { faceImage, hubText, moment, stamp, t } from "./i18n.js";
import { send } from "./hub.js";
import { FOREIGN, copyButton, foreign, rich } from "./markdown.js";
import { steps } from "./steps.js";
import { backgroundButton, progress } from "./progress.js";
import { renderAsk } from "./asks.js";
import { fileButtons, picture } from "./attachments.js";
import { machineCards, machineName } from "./machines.js";
import { markWaiting } from "./waiting.js";
import { earlier, isBusy, isChild, prompt, title } from "./conversations.js";
import { duration } from "./call.js";

// What the turn never tells while a permission request waits. A tool call proves nothing: Claude runs some side by side.
// A text proves something only after a tool's result: the one written just before a request can be told after it
const SETTLES = new Set(["reply", "failed", "died", "prompt", "cleared", "moved"]);

// What a call leaves in the history, which may fall in the middle of a turn and is no part of it
const CALLED = new Set(["user_voice", "her_voice", "call_ended"]);

// A following event can change the last message (reply or child brief), extend the last group of tools or settle a request.
let tail;
export function renderThread(append = false) {
	const thread = $("thread");
	const history = state.current ? state.events.get(state.current) || [] : [];
	const last = history.at(-1);
	const resume = append && tail?.history === history && (last.kind !== "result" || tail.tools?.has(last.use));
	const start = resume ? tail.start : 0;
	const kept = resume ? tail.kept : 0;
	const events = history.slice(start);
	tail = null;
	const drafts = state.childDrafts.get(state.current) || [];
	if (!events.length && !drafts.length && !isBusy(state.current)) {
		const empty = element("div", "empty");
		const face = faceImage("face");
		const waiting = state.loaded.has(state.current) ? t("noMessages") : t("loading");
		if (state.unreachable.has(state.current)) empty.append(face, element("div", "alert", t("loadFailed", state.unreachable.get(state.current))));
		else empty.append(face, element("div", "", state.current ? waiting : t("whatAbout")));
		if (!state.current) empty.append(machineCards());
		thread.replaceChildren(empty);
		return;
	}
	const nodes = [];
	if (!kept && state.earlier.has(state.current) && history.length) {
		const more = element("button", "earlier", t("earlier"));
		more.onclick = async () => {
			more.disabled = true;
			await earlier();
			more.disabled = false;
		};
		nodes.push(more);
	}
	const results = new Map(events.filter((event) => event.kind === "result").map((event) => [event.use, event]));
	const expired = new Set(events.filter((event) => event.kind === "expired").map((event) => event.request));
	const brief = isChild(state.current) && !state.earlier.has(state.current) && history.find((event) => event.kind === "prompt");
	const said = events.findLastIndex((event) => event.kind === "said");
	const settled = events.findLastIndex((event, index) => SETTLES.has(event.kind) || (event.kind === "result" && index < said));
	const closed = new Set(events.filter((event) => ["answered", "expired"].includes(event.kind)).map((event) => event.request));
	// A sister session goes on while one of its agents waits: only its machine knows that a request is settled
	const child = state.conversations.get(state.current)?.child;
	const open = child ? () => child === "running" : (index) => index > settled;
	const waiting = events.filter((event, index) => event.kind === "asked" && open(index) && !closed.has(event.request));
	let tools = [];
	events.forEach((event, index) => {
		if (["tool", "thought"].includes(event.kind)) {
			tools.push(event);
			return;
		}
		if (["result", "answered"].includes(event.kind)) return;
		if (tools.length) nodes.push(steps(tools, results, false));
		tools = [];
		const called = CALLED.has(event.kind);
		if (!called && (!waiting.length || event === waiting[0])) tail = { history, start: start + index, kept: kept + nodes.length };
		const next = events.slice(index + 1).find((each) => !CALLED.has(each.kind));
		const node = event.kind === "asked"
			? renderAsk(event, waiting.includes(event), expired.has(event.request))
			: called ? renderCalled(event) : renderEvent(event, next, brief);
		if (node && event.kind !== "asked") node.append(stamp(event.at));
		if (node) {
			if (event.id) node.dataset.event = String(event.id);
			nodes.push(node);
		}
	});
	if (tools.length) {
		if (!waiting.length) tail = {
			history, start: start + events.indexOf(tools[0]), kept: kept + nodes.length,
			tools: new Set(tools.map((tool) => tool.use)),
		};
		nodes.push(steps(tools, results, isBusy(state.current)));
	}
	if (state.conversations.get(state.current)?.child === "failed") nodes.push(element("div", "alert", t("childFailedNote")));
	for (const draft of drafts) nodes.push(childPrompt(draft, true, false));
	if (isBusy(state.current) || drafts.some((draft) => draft.opens)) {
		const typing = element("div", "typing");
		typing.append(element("span"), element("span"), element("span"), progress(state.current), backgroundButton(state.current));
		nodes.push(typing);
	}
	nodes.push(...(state.queues[state.current] || []).map(queued));
	// Built again at every render, so that it goes as soon as a message follows the clear
	const boundary = history.findLast((event) => ["cleared", "prompt", "moved"].includes(event.kind));
	if (boundary?.kind === "cleared" && boundary.session !== undefined) nodes.push(undoClear(state.current));
	if (state.late.has(state.current) && !state.keptWaiting.has(state.current)) nodes.push(lateCard(state.current));
	const stick = state.stick || history.length < 3;
	const active = /** @type {HTMLElement | null} */ (document.activeElement);
	const focused = active?.dataset?.keep && active;
	if (kept) {
		while (thread.childElementCount > kept) thread.lastElementChild.remove();
		thread.append(...nodes);
	} else thread.replaceChildren(...nodes);
	markWaiting();
	if (focused) keepTyping(thread, focused);
	if (stick) toBottom();
}

// The field of a card of questions the user was typing into, built again by a render, takes back the focus and the caret,
// so that the phone's keyboard stays open
function keepTyping(thread, before) {
	const fields = /** @type {NodeListOf<HTMLInputElement>} */ (thread.querySelectorAll("input[data-keep]"));
	const field = [...fields].find((each) => each.dataset.keep === before.dataset.keep);
	if (!field || field.disabled || !field.closest(".picked")) return;
	field.focus({ preventScroll: true });
	field.setSelectionRange(before.selectionStart, before.selectionEnd);
}

function renderCalled(event) {
	if (event.kind === "call_ended") return element("div", "moved", t("callEnded", duration(event.seconds)));
	const mine = event.kind === "user_voice";
	const node = element("div", `msg spoken ${mine ? "mine" : "hers"}`, event.text);
	node.dataset.by = t(mine ? "youInCall" : "sheInCall");
	return node;
}

function renderEvent(event, next, brief) {
	switch (event.kind) {
		case "prompt": {
			if (event.origin) return written(event);
			if (FOREIGN.test(event.text || "")) return foreign(event.text);
			if (isChild(state.current)) return childPrompt(event, !next, event === brief);
			const node = element("div", "msg mine");
			if (event.images?.length) node.append(pictureRow(event.images));
			const text = event.text || "";
			wireMessageMenu(node, text, event.images);
			if (event.heard) {
				const heard = element("div", "heard");
				heard.append(element("div", "version", t("heardAs")), element("div", "", event.heard));
				node.append(heard, element("div", "version corrected-as", t("correctedAs")));
			}
			node.append(rich(element("div", "fold"), text));
			if (text.length > 720 || text.split("\n").length > 12) node.append(foldButton(node, event));
			if (event.heard) node.append(heardMark(node, event));
			return node;
		}
		case "said": {
			// The last text of a turn comes again as its reply, whole, where its lines may reach the PC's hooks out of order
			if (next?.kind === "reply" && next.text?.includes(event.text.split("\n", 1)[0])) return null;
			const node = rich(element("div", "msg interim"), event.text);
			node.append(...fileButtons(state.current, event.text));
			return node;
		}
		case "reply": {
			// A turn may end without a word
			if (!event.text) return null;
			const text = hubText(event.text);
			const node = rich(element("div", "msg hers"), text);
			node.append(...fileButtons(state.current, text), copyButton(() => text));
			return node;
		}
		case "failed": {
			// Only the last turn may still be waiting for its limit to reset
			if (event.retry_at && !next && !isBusy(state.current)) return limitCard(event.retry_at);
			const alert = element("div", "alert", t("failed", hubText(event.text)));
			if (event.retry_at || /rate[_ ]limit|usage limit|quota|hit your [\w -]*limit/i.test(event.text)) alert.append(" ", providerButton("info", "chooseProvider"));
			return alert;
		}
		case "died":
			return element("div", "alert", t("died"));
		case "moved":
			return movedNote(event);
		case "sister":
			return element("div", "moved", t("madeSister"));
		case "cleared":
			return element("div", "cleared", t("cleared"));
		default:
			return null;
	}
}

function undoClear(id) {
	const button = element("button", "earlier", t("undoClear"));
	button.classList.add("undo-clear");
	button.type = "button";
	button.onclick = () => send({ kind: "unclear", conversation: id }) || notice(t("noConnection"));
	return button;
}

// The turn a plan's limit ended: the conversation may go on by itself once it resets, try again now or change provider
function limitCard(retryAt) {
	const id = state.current;
	const resumeAt = state.conversations.get(id)?.resume_at;
	const card = element("div", "ask late");
	const when = resumeAt ? t("resumingAt", moment(resumeAt)) : t("limitResetsAt", moment(retryAt));
	card.append(element("div", "what", t("limitReached")), element("div", "subtitle", when));
	const toggle = element("label", "toggle");
	const box = element("input");
	box.type = "checkbox";
	box.checked = Boolean(resumeAt);
	box.onchange = () => send({ kind: "resume", conversation: id, at: box.checked ? retryAt : 0 }) || notice(t("noConnection"));
	toggle.append(element("span", "", t("autoContinue")), box);
	const retry = element("button", "yes", t("tryAgain"));
	retry.type = "button";
	retry.onclick = () => prompt("Continue.", []);
	const buttons = element("div", "buttons");
	buttons.append(retry, providerButton("no", "otherModel"));
	// Past the reset, there is nothing left to wait for
	card.append(...(retryAt * 1000 > Date.now() ? [toggle] : []), buttons);
	return card;
}

/**
 * @param {string} className
 * @param {"chooseProvider" | "otherModel"} label
 */
function providerButton(className, label) {
	const button = element("button", className, t(label));
	button.type = "button";
	button.onclick = () => /** @type {HTMLButtonElement | null} */ (document.querySelector("#where .model-button"))?.click();
	return button;
}

// A long prompt shows its first lines until the user unfolds it
function foldButton(node, event) {
	const key = `${state.current}:prompt:${event.at}`;
	const button = element("button", "unfold");
	button.type = "button";
	const show = () => {
		node.classList.toggle("folded", !unfolded.get(key));
		button.textContent = t(unfolded.get(key) ? "showLess" : "showMore");
	};
	button.onclick = () => {
		unfolded.set(key, !unfolded.get(key));
		show();
	};
	show();
	return button;
}

// Where a conversation went, whole from its copy or with its history only, and what did not follow it
function movedNote(event) {
	const lines = [t(event.whole ? "moved" : "movedHistory", machineName(event.from || ""), machineName(event.runner || ""))];
	if (event.folder) lines.push(t("movedFolder", event.folder));
	if (event.servers?.length) lines.push(t("movedServers", event.servers.join(", ")));
	return element("div", "moved", lines.join(" "));
}

// A spoken prompt Haiku corrected: under the mouse, its mark puts what was heard in place of the text,
// and a click or a tap shows both versions in the prompt until the next one
function heardMark(node, event) {
	const key = `${state.current}:heard:${event.at}`;
	const box = element("div", "heard-box");
	const button = element("button", "heard-mark", t("corrected"));
	button.type = "button";
	button.setAttribute("aria-label", `${t("corrected")}. ${t("heardAs")}: ${event.heard}`);
	// The bubble keeps at least its height and the thread scrolls by what a longer text moved the mark, so that it stays under the pointer
	const hear = (heard) => {
		const before = button.getBoundingClientRect().top;
		node.style.minHeight = heard ? `${node.offsetHeight}px` : "";
		node.classList.toggle("hearing", heard);
		$("thread").scrollTop += button.getBoundingClientRect().top - before;
	};
	const show = () => {
		node.classList.toggle("whisper", Boolean(unfolded.get(key)));
		button.setAttribute("aria-expanded", String(Boolean(unfolded.get(key))));
	};
	// A finger has no hover: only the mouse swaps the text, and not while both versions show
	button.onpointerenter = (pointer) => hear(pointer.pointerType === "mouse" && !unfolded.get(key));
	button.onpointerleave = () => hear(false);
	button.onclick = () => {
		hear(false);
		unfolded.set(key, !unfolded.get(key));
		show();
	};
	box.append(button);
	show();
	return box;
}

// A prompt the app wrote itself, such as the order to read a child session's report: neither the user's nor hers
function written(event) {
	const node = element("div", "msg written");
	const label = element("div", "from");
	label.append(faceImage(), element("span", "", t(event.origin === "app" ? "toldAgain" : "fromChild")));
	node.append(label);
	return rich(node, event.text || "");
}

// What Claire, or the user from the PC, told a child session: a card as another session's message is, open when it is the last event
function childPrompt(event, last, first) {
	const node = element("details", "msg agent child-prompt");
	const key = `${state.current}:told:${event.at}`;
	node.open = unfolded.get(key) ?? last;
	node.ontoggle = () => unfolded.set(key, node.open);
	node.append(element("summary", "", t(first ? "childBrief" : "childPrompt")));
	let text = event.text || "";
	if (event.images?.length) {
		node.append(pictureRow(event.images));
		// Its text also names them, as the files the session read them from
		text = text.replace(/\s*\(pictures: [^)]*\)$/, "");
	}
	return rich(node, text);
}

function pictureRow(names) {
	const row = element("div", "pictures");
	row.append(...names.map(picture));
	return row;
}

// A prompt sent while the turn runs: it waits at the bottom until the turn's next step takes it,
// and may still be cancelled, or sent at once by interrupting the step
function queued(item) {
	const node = element("div", "msg mine queued");
	const runner = state.conversations.get(state.current)?.runner;
	const away = Boolean(runner) && !state.runners.includes(runner);
	const waiting = away ? t("queuedAway", machineName(runner)) : t("queuedWaiting");
	node.append(element("div", "waiting", item.held ? t("queuedHeld") : waiting));
	if (item.images) node.append(element("div", "waiting", item.images > 1 ? t("images", item.images) : t("oneImage")));
	if (item.text) rich(node, item.text);
	const actions = element("div", "actions");
	const action = (label, message) => {
		const button = element("button", "", t(label));
		button.type = "button";
		button.onclick = () => send({ conversation: state.current, ...message });
		actions.append(button);
	};
	action("cancel", { kind: "unqueue", id: item.id });
	// A machine that is away runs no step to interrupt
	if (!away) action("sendNow", { kind: "send_now" });
	node.append(actions);
	return node;
}

// The machine of the conversation stayed away past the hub's grace: its prompts keep waiting for it, unless the user
// cancels them or moves the conversation by hand to a machine that resumes it from its history
function lateCard(id) {
	const conversation = state.conversations.get(id);
	const card = element("div", "ask late");
	card.append(element("div", "what", t("lateTitle", machineName(conversation.runner))));
	const buttons = element("div", "buttons");
	const choice = (text, className, onClick) => {
		const button = element("button", className, text);
		button.type = "button";
		button.onclick = onClick;
		buttons.append(button);
	};
	choice(t("keepWaiting"), "yes", () => {
		state.keptWaiting.add(id);
		renderThread();
	});
	choice(t("cancelWaiting"), "no", () => {
		for (const item of state.queues[id] || []) if (!item.held) send({ kind: "unqueue", conversation: id, id: item.id });
	});
	for (const machine of state.runners.filter((machine) => machine !== conversation.runner)) {
		choice(t("moveTo", machineName(machine)), "no", async () => {
			if (await confirmAction(t("moveConfirm", title(conversation), machineName(machine)), "moveConversation")) send({ kind: "move", conversation: id, runner: machine });
		});
	}
	card.append(buttons);
	return card;
}

export function notice(text) {
	$("thread").append(element("div", "alert", text));
	toBottom();
}

// The thread follows its end while the reader is there: after a render, a picture that loads, or the composer that shrinks
export function toBottom() {
	state.stick = true;
	$("thread").scrollTop = $("thread").scrollHeight;
	showJump();
}

// The button back down shows while the reader is above the end, and drops its dot once back there
export function showJump() {
	$("jump").hidden = state.stick;
	if (state.stick) $("jump").classList.remove("new");
}
