// @ts-check

export const TOKEN_KEY = "claire.token";
export const SPEAK_KEY = "claire.speak";
export const CURRENT_KEY = "claire.current";
export const PLACES_KEY = "claire.places";
export const ZONE_KEY = "claire.zone";
export const SECONDS_KEY = "claire.seconds";
export const MEASURE_KEY = "claire.measure";
export const LANG_KEY = "claire.lang";
export const CONTEXT_KEY = "claire.context-choice";
export const CHILDREN_KEY = "claire.children";

// The version of the hub's protocol this page speaks, that of `PROTOCOL` in `hub_protocol/__init__.py`
export const PROTOCOL = 1;

/**
 * What the hub tells of a conversation, kept as it comes
 * @typedef {object} Conversation
 * @property {string} id
 * @property {string} [title]
 * @property {string} [runner] The machine that holds it
 * @property {string} [child] The state of a sister session, absent for a conversation of her own
 * @property {string} [model]
 * @property {string} [effort]
 * @property {string} [account]
 * @property {string} [cwd]
 * @property {number} [updated] Seconds since the epoch
 */

export const state = {
	token: "",
	socket: null,
	retry: 0,
	failures: 0,
	/** @type {Map<string, Conversation>} */
	conversations: new Map(),
	current: "",
	runners: [],
	picked: "",
	draft: { model: "", effort: "" },
	outdated: false,
	machines: {},
	limits: {},
	places: {},
	events: new Map(),
	loaded: new Set(),
	loading: new Map(),
	unreachable: new Map(),
	busy: new Set(),
	stick: true,
	unread: new Set(),
	answered: new Set(),
	// What is picked and typed on each card of questions not answered yet, by conversation and request
	drafts: new Map(),
	// The text of the prompt this page sent from the new conversation's page, whose echo opens the conversation it created
	pending: null,
	voice: "",
	speech: false,
	said: 0,
	attachments: [],
	queues: {},
	// The conversations whose machine stayed away past the hub's grace, their prompts still waiting for it
	late: new Set(),
	// The late conversations whose warning the user closed to keep waiting, until the machine is late again
	keptWaiting: new Set(),
	// The page that takes the place of the conversation: empty, settings or consumption
	page: "",
	// Whether each conversation's context panel was opened or closed on this device, by its own choice
	contextChoice: JSON.parse(load(CONTEXT_KEY) || "{}"),
	// What last filled each conversation's context, as the hub told it
	contexts: {},
	// Whether the list shows the child sessions that ended, those running or open being always shown
	childrenOpen: load(CHILDREN_KEY) === "1",
	// The items dropped for the PC, by the request that asks it where they lie, unique as every page is told the answers
	locating: new Map(),
	// The PC's tool matrix as the hub last had it, null before the PC ever told it
	matrix: null,
};

// Storage can be refused in a private window: the page still works, it only forgets
export function load(key) {
	try { return localStorage.getItem(key) || ""; } catch { return ""; }
}
export function save(key, value) {
	try { value ? localStorage.setItem(key, value) : localStorage.removeItem(key); } catch { /* not kept */ }
}

// Whether each foldable block of the thread was last left open, kept across its renders
export const unfolded = new Map();
