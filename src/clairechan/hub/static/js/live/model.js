// @ts-check

import { state } from "../state.js";
import { $ } from "../dom.js";
import { t } from "../i18n.js";
import { api } from "../hub.js";
import { isBusy, title } from "../conversations.js";
import { chosen, machineName } from "../machines.js";
import { describe } from "../steps.js";

// What the live view shows: the sessions as the hub tells them when asked, each kept up to date by the steps that come
// in between, and what happened lately

/** @typedef {{ id?: number, kind?: string, at?: number, text?: string, tool?: string, input?: Record<string, any>, request?: string, detail?: Record<string, any> }} Step */
/** @typedef {{ map: string, idea: string, path: string[], tasks: Protocol.ToClient.Planned[] }} Linked */
/** @typedef {{ conversation: string, since?: number, tools?: number, steps?: Step[], said?: string, ended?: Step, asked?: Step, work?: Linked, dream?: boolean }} Session */
/** @typedef {{ id: number, at: number, kind: string, conversation: string, text?: string, name?: string, to?: string, to_name?: string, refused?: string }} Moment */

// The colors of the maps' branches, one per project
const HUES = ["orange", "green", "red", "purple", "blue", "pink", "teal", "sky", "lime", "yellow"];
// How many of its last tool calls a session keeps, as the hub gives them
const STEPS = 6;
// How long the steps that come are gathered before the hub is asked again
const REFRESH_MS = 1200;
// The events that only change what a session shown already tells: the hub is not asked again for them
const QUIET = new Set(["tool", "said", "thought", "result", "live", "place", "limits"]);

export const view = {
	/** @type {Map<string, Session>} */
	sessions: new Map(),
	/** @type {Moment[]} */
	moments: [],
	// Told once what is shown changed, with the moments that are new
	/** @type {(fresh: Moment[]) => void} */
	changed: () => {},
};

let timer = 0;
let frame = 0;

// Asks the hub again, once for the events that come together
export function refresh(wait = REFRESH_MS) {
	timer ||= window.setTimeout(read, wait);
}

async function read() {
	// An event that comes while the hub answers asks again
	timer = 0;
	let data;
	try {
		data = await (await api("/api/live")).json();
	} catch {
		// The view stays as it was while the hub is away: its next hello reads it again
		return;
	}
	const known = new Set(view.moments.map(key));
	const first = !view.moments.length && !view.sessions.size;
	view.sessions = new Map(data.sessions.map((/** @type {Session} */ session) => [session.conversation, session]));
	view.moments = data.moments;
	view.changed(first ? [] : view.moments.filter((moment) => !known.has(key(moment))));
}

/** @param {Moment} moment */
export const key = (moment) => `${moment.kind}:${moment.id}`;

// Shows again what the steps changed, once a frame
export function redraw() {
	frame ||= requestAnimationFrame(() => {
		frame = 0;
		view.changed([]);
	});
}

/**
 * Follows a step or a change of a conversation: a tool call or a text goes to its session at once,
 * and what starts, holds up or ends a turn has the hub read again
 * @param {string} id
 * @param {Record<string, any>} event
 */
export function follow(id, event) {
	if (state.page !== "live") return;
	const session = view.sessions.get(id);
	// A sister session is told again at each of its steps: only a new state changes what the view shows of it
	if (event.kind === "conversation" && state.conversations.get(id)?.child === event.child) return redraw();
	// A session the view lacks shows once it does something
	if (!QUIET.has(event.kind) || (!session && (event.kind === "tool" || event.kind === "said"))) return refresh();
	if (!session) return;
	if (event.kind === "said") session.said = event.text;
	if (event.kind === "tool") session.tools = (session.tools || 0) + 1;
	if (event.kind === "tool" || (event.kind === "said" && session.dream)) {
		session.steps = [...(session.steps || []), event].slice(session.dream ? 0 : -STEPS);
		delete session.ended;
	}
	redraw();
}

/** @param {Protocol.ToClient.Dismissed} message */
export function onDismissed({ conversation }) {
	view.sessions.delete(conversation);
	redraw();
}

// How long something lasts or lasted, to the minute
/** @param {number} seconds */
export function lasting(seconds) {
	const total = Math.max(0, Math.round(seconds));
	if (total < 60) return t("liveSeconds", total);
	if (total < 3600) return t("liveMinutes", Math.floor(total / 60));
	return t("liveHours", Math.floor(total / 3600), String(Math.floor((total % 3600) / 60)).padStart(2, "0"));
}

/**
 * What a request asks the user: its first question, else what its tool would do
 * @param {Step} asked
 */
export function question(asked) {
	return asked.detail?.questions?.[0]?.question || asked.detail?.subtitle || describe(asked.tool, asked.input);
}

/**
 * What a card and the panel tell of a session
 * @param {Session} session
 */
export function facts(session) {
	const id = session.conversation;
	const conversation = state.conversations.get(id) || { id, title: "", runner: "", cwd: "", child: "" };
	const folder = (state.places[id]?.cwd || conversation.cwd || "").split(/[\\/]/).filter(Boolean).at(-1);
	const project = session.dream ? t("liveDream") : folder || $("her-name").textContent;
	const listed = state.live[id]?.plan || [];
	const fromMap = !listed.length && Boolean(session.work?.tasks.length);
	const plan = fromMap ? session.work.tasks : listed;
	const doing = plan.find((step) => step.status === "in_progress");
	const last = session.steps?.filter((step) => step.kind !== "said").at(-1);
	const working = isBusy(id);
	const failed = conversation.child === "failed" || (!working && Boolean(session.ended) && session.ended.kind !== "reply");
	/** @type {"ask" | "work" | "failed" | "done"} */
	const status = session.asked && working ? "ask" : working ? "work" : failed ? "failed" : "done";
	const { modelLabel, effortLabel, effort, model, placed } = chosen(conversation);
	// A session whose model nothing told yet names none
	const named = model || placed ? [modelLabel, effort ? effortLabel : ""].filter(Boolean).join(" ") : "";

	let now = session.said || session.ended?.text || "";
	if (status === "ask") now = question(session.asked);
	else if (status === "work") now = doing?.doing || doing?.subject || (last ? describe(last.tool, last.input) : t("progressThinking"));
	return {
		id, status, project, plan, fromMap, now, last,
		name: title(conversation),
		hue: session.dream ? "dark" : HUES[[...project].reduce((sum, letter) => (sum * 31 + letter.charCodeAt(0)) % 9973, 7) % HUES.length],
		done: plan.filter((step) => step.status === "completed").length,
		// Its model and its machine, as a card and the panel name them together
		where: [named, machineName(conversation.runner || "pc")].filter(Boolean).join(", "),
		// A turn that ended tells when, one that runs since when
		ended: status === "work" || status === "ask" ? 0 : session.ended?.at || 0,
	};
}

/** @typedef {ReturnType<typeof facts>} Facts */
