// @ts-check

import { state } from "../state.js";
import { $, element } from "../dom.js";
import { t, when } from "../i18n.js";
import { send } from "../hub.js";
import { rich } from "../markdown.js";
import { open } from "../conversations.js";
import { describe } from "../steps.js";
import { showMessages } from "../session-messages.js";
import { pickIdea, showIdea } from "../maps/page.js";
import { facts, lasting, question, view } from "./model.js";
import { link } from "./works.js";

// What a session of the live view tells once picked: what it said last, its steps, what it did, the messages it exchanged
// and the idea it works on, with a box to write to it

const CLOSE = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"/></svg>';
const SEND = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M4 12l16-8-6 16-2.5-6.5z"/></svg>';
// How many of the messages a session exchanged its panel lists, the others being a press away
const MESSAGES = 4;

// The session the panel was built for, and what it last showed of it
let built = "";
let drawn = "";

/**
 * @param {string} text
 * @param {() => void} act
 * @param {string} className
 */
function button(text, act, className = "live-action") {
	const made = element("button", className, text);
	made.type = "button";
	made.onclick = act;
	return made;
}

/** @param {string} heading @param {(Node | string)[]} children */
function section(heading, ...children) {
	const made = element("section", "live-section");
	made.append(element("h3", "", heading), ...children);
	return made;
}

/**
 * @param {string} id The session picked, none to close the panel
 * @param {number} now In seconds since 1970
 * @param {() => void} close
 */
export function drawPanel(id, now, close) {
	const panel = $("live-panel");
	const session = view.sessions.get(id);
	panel.hidden = !session;
	if (!session) {
		built = drawn = "";
		return;
	}
	const shown = facts(session);
	if (built !== id) build(panel, id, shown.name, close);
	built = id;

	const running = shown.status === "work" || shown.status === "ask";
	const since = running ? t("liveSince", lasting(now - (session.since || now))) : shown.ended ? t(shown.status === "failed" ? "liveFailedAt" : "liveEndedAt", when(shown.ended)) : "";
	panel.querySelector("h2").textContent = shown.name;
	panel.querySelector(".live-panel-sub").textContent = [shown.where, since].filter(Boolean).join(", ");
	panel.dataset.status = shown.status;

	// Left as it is while nothing of it changed, so that what the user selects in it stays selected
	const messages = view.moments.filter((moment) => moment.kind === "message" && [moment.conversation, moment.to].includes(id));
	const signature = JSON.stringify([session, shown.plan, messages.length]);
	if (signature === drawn) return;
	drawn = signature;
	panel.querySelector(".live-panel-body").replaceChildren(...sections(session, shown, messages));
}

/**
 * @param {HTMLElement} panel
 * @param {string} id
 * @param {string} name
 * @param {() => void} close
 */
function build(panel, id, name, close) {
	drawn = "";
	const head = element("header", "live-panel-head");
	const titles = element("div", "live-panel-titles");
	titles.append(element("h2"), element("p", "live-panel-sub"));
	titles.firstElementChild.id = "live-panel-title";
	const closing = button("", close, "icon small");
	closing.innerHTML = CLOSE;
	closing.ariaLabel = closing.title = t("close");
	head.append(titles, closing);

	const form = element("form", "live-write");
	const text = element("textarea");
	text.rows = 1;
	text.placeholder = text.ariaLabel = t("liveWriteTo", name);
	text.enterKeyHint = "send";
	const sending = element("button", "icon send");
	sending.type = "submit";
	sending.innerHTML = SEND;
	sending.ariaLabel = t("send");
	const told = element("p", "live-told");
	told.setAttribute("role", "status");
	text.onkeydown = (event) => {
		if (event.key !== "Enter" || event.shiftKey || event.isComposing) return;
		event.preventDefault();
		form.requestSubmit();
	};
	form.onsubmit = (event) => {
		event.preventDefault();
		if (!text.value.trim()) return;
		const sent = send({ kind: "prompt", conversation: id, text: text.value.trim() });
		told.textContent = t(sent ? "liveSent" : "noConnection");
		if (sent) text.value = "";
	};
	form.append(text, sending, told);
	panel.replaceChildren(head, element("div", "live-panel-body"), form);
}

/**
 * @param {import("./model.js").Session} session
 * @param {import("./model.js").Facts} shown
 * @param {import("./model.js").Moment[]} messages
 */
function sections(session, shown, messages) {
	const { id } = shown;
	const made = [];
	if (shown.status === "ask") {
		const ask = element("div", "live-ask");
		ask.append(element("strong", "", t("liveWaits")), element("p", "", question(session.asked)), button(t("liveAnswer"), () => open(id), "new"));
		made.push(ask);
	}
	if (session.said) made.push(section(t("liveLastSaid"), rich(element("div", "live-said"), session.said)));

	if (shown.plan.length) {
		const list = element("ol", "live-plan");
		for (const step of shown.plan) {
			const row = element("li", "", step.status === "in_progress" && step.doing ? step.doing : step.subject);
			row.dataset.status = step.status;
			list.append(row);
		}
		made.push(section(t(shown.fromMap ? "liveStepsFromMap" : "liveSteps", shown.done, shown.plan.length), list));
	} else made.push(section(t("liveSteps", 0, 0), element("p", "live-note", t("liveNoSteps"))));

	const actions = (session.steps || []).filter((step) => step.kind !== "said").reverse();
	if (actions.length) {
		const list = element("ol", "live-actions");
		for (const step of actions) {
			const row = element("li");
			row.append(element("time", "", step.at ? when(step.at) : ""), element("span", "", describe(step.tool, step.input)));
			list.append(row);
		}
		made.push(section(t("liveActions"), list));
	}

	if (messages.length) {
		const list = element("ol", "live-letters");
		for (const moment of messages.slice(-MESSAGES).reverse()) {
			const mine = moment.conversation === id;
			const other = mine ? state.conversations.get(moment.to)?.title || moment.to_name : state.conversations.get(moment.conversation)?.title || moment.name;
			const row = element("li");
			row.dataset.way = mine ? "sent" : "received";
			row.append(element("strong", "", t(mine ? "liveTo" : "liveFrom", other || t("liveSomeone"))), element("p", "", moment.refused || moment.text));
			list.append(row);
		}
		made.push(section(t("liveMessages"), list, button(t("liveAllMessages"), () => showMessages(id))));
	}

	const work = element("div", "live-work");
	if (session.work) {
		work.append(
			element("p", "live-path", session.work.path.map((part) => part.split("\n")[0]).join(" > ")),
			button(t("liveSeeIdea"), () => showIdea(session.work.map, session.work.idea)),
			button(t("liveChangeIdea"), () => pickIdea(id, shown.name, session.work.map)),
			button(t("liveUnlink"), () => link(id)),
		);
	} else work.append(element("p", "live-note", t("liveNoIdea")), button(t("liveLinkIdea"), () => pickIdea(id, shown.name)));
	made.push(section(t("liveWorksOn"), work), button(t("liveOpen"), () => open(id)));
	return made;
}
