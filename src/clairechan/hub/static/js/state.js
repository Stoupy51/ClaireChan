// @ts-check

export const TOKEN_KEY = "claire.token";
export const SPEAK_KEY = "claire.speak";
export const CURRENT_KEY = "claire.current";
export const PLACES_KEY = "claire.places";
export const LIMITS_KEY = "claire.limits";
export const ZONE_KEY = "claire.zone";
export const SECONDS_KEY = "claire.seconds";
export const MEASURE_KEY = "claire.measure";
export const LANG_KEY = "claire.lang";
export const CONTEXT_KEY = "claire.context-choice";
export const CHILDREN_KEY = "claire.children";

// The version of the hub's protocol this page speaks, that of `PROTOCOL` in `hub_protocol/__init__.py`
export const PROTOCOL = 1;

export const state = {
	token: "",
	socket: null,
	retry: 0,
	failures: 0,
	/** @type {Map<string, Protocol.ToClient.Listed>} */
	conversations: new Map(),
	current: "",
	runners: [],
	picked: "",
	pickedByHand: false,
	draft: { model: "", effort: "" },
	outdated: false,
	machines: {},
	limits: JSON.parse(load(LIMITS_KEY) || "{}"),
	/** @type {Omit<Protocol.ToClient.Accounts, "kind">} */
	accounts: { names: [], preferred: "", models: {} },
	places: {},
	events: new Map(),
	loaded: new Set(),
	earlier: new Set(),
	loading: new Map(),
	unreachable: new Map(),
	busy: new Set(),
	/** How far each conversation's turn is, as the hub last told it
	 * @type {Record<string, Omit<Protocol.ToClient.Live, "kind">>} */
	live: {},
	stick: true,
	unread: new Set(),
	answered: new Set(),
	// What is picked and typed on each card of questions not answered yet, by conversation and request
	drafts: new Map(),
	// The text of the prompt this page sent from the new conversation's page, whose echo opens the conversation it created
	pending: null,
	// The messages to each sister session until its steps tell them. One sent while it was idle `opens` its turn, at work from then on
	childDrafts: new Map(),
	// The event of the last call left to run in the background, which the turn waits for no more
	backgrounded: undefined,
	voice: "",
	speech: false,
	said: 0,
	// The conversation this page is on a call with, empty outside of a call
	calling: "",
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
