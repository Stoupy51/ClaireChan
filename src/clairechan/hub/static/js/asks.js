// @ts-check

import { state } from "./state.js";
import { element } from "./dom.js";
import { confirmAction } from "./dialog.js";
import { t } from "./i18n.js";
import { send } from "./hub.js";
import { renderThread } from "./thread.js";
import { summary } from "./steps.js";

// The tools that only read: anything else, which writes or runs a command, is allowed from the phone only once confirmed
const READ_ONLY = new Set(["Read", "Glob", "Grep", "LS", "NotebookRead", "WebSearch", "TodoWrite"]);
const confirmed = async (event) => READ_ONLY.has(event.tool) || await confirmAction(t("allowConfirm", event.tool, summary(event.input)));

function verdict(id, request, allowed, answers) {
	if (send({ kind: "verdict", conversation: id, request, allowed, answers })) {
		state.answered.add(`${id}/${request}`);
		state.drafts.delete(`${id}/${request}`);
		renderThread();
	}
}

// The built-in tools by what they do, as the hub names them in a permission request's detail
const ASKED_TOOLS = {
	"Run a command": "toolRun",
	"Run a PowerShell command": "toolPowerShell",
	"Edit a file": "toolEdit",
	"Write a file": "toolWrite",
	"Read a file": "toolRead",
	"Edit a notebook": "toolNotebook",
	"Fetch a web page": "toolFetch",
	"Search the web": "toolSearch",
	"Start an agent": "toolAgent",
};

// A call waiting for permission as the hub details it, secrets already masked: the tool, its server, its arguments,
// a long one cut with a button that shows the rest
function askDetail(detail) {
	const name = detail.server ? `${detail.tool} (MCP ${detail.server})` : ASKED_TOOLS[detail.tool] ? t(ASKED_TOOLS[detail.tool]) : detail.tool;
	const nodes = [element("div", "what", t("asks", name))];
	if (detail.subtitle) nodes.push(element("div", "subtitle", detail.subtitle));
	for (const field of detail.fields || []) {
		const row = element("div", "argument");
		const value = element(field.code ? "code" : "span", "value", field.preview);
		row.append(element("span", "label", field.label), value);
		if (field.full) {
			const more = element("button", "more", t("seeAll"));
			more.type = "button";
			more.onclick = () => {
				const open = more.textContent === t("seeAll");
				value.textContent = open ? field.full : field.preview;
				more.textContent = t(open ? "seeLess" : "seeAll");
			};
			row.append(more);
		}
		nodes.push(row);
	}
	if (detail.hidden) nodes.push(element("div", "subtitle", t("moreArguments", detail.hidden)));
	return nodes;
}

export function renderAsk(event, last, expired) {
	const id = state.current;
	const done = expired || !last || state.answered.has(`${id}/${event.request}`);
	const card = element("div", `ask${done ? " done" : ""}`);
	if (expired) card.append(element("div", "alert", t("askExpired")));
	if (event.detail?.questions?.length) return renderQuestions(card, event, done);
	if (event.detail) card.append(...askDetail(event.detail));
	else card.append(element("div", "what", t("asks", event.tool)), element("code", "", summary(event.input)));
	if (!done) {
		const buttons = element("div", "buttons");
		const yes = element("button", "yes", t("yes"));
		const no = element("button", "no", t("no"));
		yes.type = no.type = "button";
		yes.onclick = async () => await confirmed(event) && verdict(id, event.request, true);
		no.onclick = () => verdict(id, event.request, false);
		buttons.append(yes, no);
		card.append(buttons);
	}
	return card;
}

// Claude's questions, each a list in the order her bubble numbers it for the voice: its options, a field for an answer of the
// user's own, then after the last question Chat about this, which refuses them to talk them over as Claude Code's own button
// does. A touch only picks: in a question with a single answer, the choice touched, the field included, is the only one
// picked, and Chat about this unpicks every other choice of the card. Send, at the end, goes once each question has an answer
// or Chat about this is picked, the labels picked and the text typed joined by commas as Claude Code joins them. What is
// picked and typed lives in `state.drafts`, so that a render of the thread, which builds the card again, keeps it
function renderQuestions(card, event, done) {
	const id = state.current;
	const { questions } = event.detail;
	const key = `${id}/${event.request}`;
	if (!state.drafts.has(key)) state.drafts.set(key, { chatting: false, picks: questions.map(() => ({ chosen: new Set(), own: false, typed: "" })) });
	const draft = state.drafts.get(key);
	const said = (question, pick) => {
		const typed = pick.own ? pick.typed.trim() : "";
		return [...question.options.map((option) => option.label).filter((label) => pick.chosen.has(label)), ...(typed ? [typed] : [])].join(", ");
	};
	const answers = () => Object.fromEntries(questions.map((question, place) => [question.question, said(question, draft.picks[place])]).filter(([, text]) => text));
	const updates = [];
	const refresh = () => updates.forEach((update) => update());
	const send = element("button", "yes send", t("send"));
	send.type = "button";
	send.onclick = () => verdict(id, event.request, !draft.chatting, draft.chatting ? undefined : answers());
	const chat = choice(t("chatAboutIt"), "", done, () => {
		draft.chatting = !draft.chatting;
		if (draft.chatting) for (const pick of draft.picks) {
			pick.chosen.clear();
			pick.own = false;
		}
		refresh();
	});
	card.append(element("div", "what", t("asks", t("toolQuestions"))));
	questions.forEach((question, place) => card.append(questionBox(question, draft, draft.picks[place], `${key}/${place}`, done, send, refresh, updates)));
	updates.push(() => {
		chat.classList.toggle("picked", draft.chatting);
		send.disabled = !draft.chatting && Object.keys(answers()).length < questions.length;
	});
	refresh();
	chat.classList.add("talk");
	card.lastChild.append(chat);
	if (!done) card.append(send);
	return card;
}

// One question of a card: its options, then the field of the user's own answer, which a touch or a key picks. Each wears
// the mark of a form, round for a single answer and square for several, where her bubble shows a number to say. Enter in the field presses Send, and any
// other key types, the handler never cancelling it
function questionBox(question, draft, pick, keep, done, send, refresh, updates) {
	const box = element("div", `argument question ${question.multiSelect ? "several" : "single"}`);
	if (question.header) box.append(element("span", "label", question.header));
	box.append(element("div", "text", question.question));
	const options = question.options.map((option) => choice(option.label, option.description, done, () => {
		const on = !pick.chosen.has(option.label);
		if (!question.multiSelect) {
			pick.chosen.clear();
			pick.own = false;
		}
		if (on) pick.chosen.add(option.label);
		else pick.chosen.delete(option.label);
		draft.chatting = false;
		refresh();
	}));
	const field = element("input", "typed");
	field.type = "text";
	field.placeholder = "...";
	field.disabled = done;
	field.value = pick.typed;
	field.dataset.keep = keep;
	const own = () => {
		if (!question.multiSelect) pick.chosen.clear();
		pick.own = true;
		draft.chatting = false;
		refresh();
	};
	field.onfocus = field.onclick = own;
	field.oninput = () => {
		pick.typed = field.value;
		own();
	};
	field.onkeydown = (key) => {
		if (key.key === "Enter" && !send.disabled) send.click();
	};
	const typing = element("label", "option own-answer");
	typing.append(element("span", "mark"), field);
	box.append(...options, typing);
	updates.push(() => {
		question.options.forEach((option, place) => options[place].classList.toggle("picked", pick.chosen.has(option.label)));
		typing.classList.toggle("picked", pick.own);
	});
	return box;
}

// One choice of a question: its mark, then its label over its description. Chat about this hides its mark, so that its label
// still lines up with those of the answers
function choice(label, description, done, onclick) {
	const button = element("button", "option");
	const body = element("span", "body");
	body.append(element("span", "", label));
	if (description) body.append(element("small", "", description));
	button.append(element("span", "mark"), body);
	button.type = "button";
	button.disabled = done;
	button.onclick = onclick;
	return button;
}
