// Written by tests/test_protocol_schema.py from the hub's messages: `CLAIRECHAN_SNAPSHOT=1 uv run pytest tests/test_protocol_schema.py` writes it again.

declare namespace Protocol {
	namespace ToClient {
		/** The accounts the connected runners' new conversations may go to, and the one the user picked, empty for none. */
		interface Accounts {
			kind: "accounts";
			names: string[];
			preferred: string;
			by_runner?: { [key: string]: string[] };
			labels?: { [key: string]: string };
			models?: { [key: string]: { [key: string]: string[] } };
			versions?: { [key: string]: { [key: string]: string } };
		}
		/** A new idea, at `index` among its siblings, last when it is -1 or past them. An empty id is given one by the hub. */
		interface Add {
			op: "add";
			idea: Idea;
			index?: number;
		}
		/** Her name and face. */
		interface Appearance {
			kind: "appearance";
			appearance: Look;
		}
		/** A file attached to an idea, a video among others. */
		interface Attachment {
			file: string;
			name: string;
			type: string;
			size: number;
		}
		/** A part of what fills a context. */
		interface Category {
			id: string;
			name: string;
			tokens: number;
			kind: string;
		}
		/** A conversation created or changed, as the runners read it, and for a sister session whether the hub rewrote the steps it keeps of it, which the clients then read again. */
		interface Changed {
			kind: "conversation";
			id: string;
			title?: string;
			runner?: string;
			account?: string;
			updated?: number;
			cwd?: string;
			session?: string;
			child?: string;
			model?: string;
			effort?: string;
			reviewer?: string;
			autocompact?: number;
			resume_at?: number;
			account_picked?: boolean;
			rewritten?: boolean;
		}
		/** A comment on an idea. */
		interface Comment {
			text: string;
			at?: number;
			by?: string;
		}
		/** What fills the conversation's context, with the tokens it gained since the measure before. */
		interface Context {
			kind: "context";
			conversation: string;
			model: string;
			used: number;
			window: number;
			categories: Category[];
			mcp_tools: string[];
			mcp_deferred: string[];
			agents: string[];
			added: number;
			estimated?: boolean;
		}
		/** A client deleted the conversation. */
		interface Deleted {
			kind: "deleted";
			conversation: string;
		}
		/** The user took a conversation out of the live view. */
		interface Dismissed {
			kind: "dismissed";
			conversation: string;
		}
		/** New values for the fields of an idea it names, the others left as they are. */
		interface Edit {
			op: "edit";
			id: string;
			title?: string;
			collapsed?: boolean;
			color?: string;
			shape?: string;
			side?: string;
			note?: string;
			image?: string;
			width?: number;
			icons?: string;
			boundary?: string;
			at?: [number, number] | null;
			task?: string;
			due?: string;
			comments?: Comment[];
			files?: Attachment[];
			links?: Link[];
			theme?: string;
			line?: string;
			font?: string;
		}
		/** Something the user asked failed, as a line for the page, about a conversation when it has one. */
		interface Error {
			kind: "error";
			text: string;
			conversation?: string;
		}
		/** What happened in a conversation, as a step of its history. */
		interface Event {
			kind: "event";
			conversation: string;
			event: { [key: string]: any };
		}
		/** Everything a client needs to show the conversations, told when it connects and when conversations were imported. `renew` asks the client for a new token, set only when it connects. */
		interface Hello {
			kind: "hello";
			conversations: Listed[];
			runners: string[];
			limits: { [key: string]: Limit };
			voice: string;
			busy: string[];
			protocol: number;
			machines: { [key: string]: string };
			speech: boolean;
			queues: { [key: string]: Queued[] };
			late: string[];
			matrix: Switches | null;
			appearance: Look;
			accounts: Accounts;
			live: { [key: string]: Live };
			works: { [key: string]: Work };
			renew?: boolean;
		}
		/** An idea of a map, its fields empty for the look the page gives it by default. */
		interface Idea {
			id?: string;
			parent?: string;
			title?: string;
			collapsed?: boolean;
			color?: string;
			shape?: string;
			side?: string;
			note?: string;
			image?: string;
			width?: number;
			icons?: string;
			boundary?: string;
			at?: [number, number] | null;
			task?: string;
			due?: string;
			comments?: Comment[];
			files?: Attachment[];
			links?: Link[];
			theme?: string;
			line?: string;
			font?: string;
		}
		/** A group of actions or a server of the matrix, with its tools. */
		interface Item {
			id: string;
			title: string;
			tools: string[];
		}
		/** How much of its windows an account used, and whether its calls still pass, as its runner last told. */
		interface Limit {
			used: { [key: string]: number };
			allowed: boolean;
			account: string;
			resets?: { [key: string]: number };
		}
		/** A connection from an idea to another anywhere in the map, not drawn while the map lacks the other. */
		interface Link {
			to: string;
			label?: string;
			color?: string;
			arrows?: string;
		}
		/** A conversation as the hub lists it, the same record its clients are told. */
		interface Listed {
			id: string;
			title?: string;
			runner?: string;
			account?: string;
			updated?: number;
			cwd?: string;
			session?: string;
			child?: string;
			model?: string;
			effort?: string;
			reviewer?: string;
			autocompact?: number;
			resume_at?: number;
			account_picked?: boolean;
		}
		/** How far the running turn is: the `tokens` the model wrote since the last prompt, the background commands that run, the list its session keeps of what it set out to do, and the start of each prompt `waiting` for Claude Code to read it. */
		interface Live {
			kind: "live";
			tokens: number;
			tasks: number;
			plan?: Planned[];
			waiting?: string[];
		}
		/** The paths of the items a client dropped into its page, or of the file it asked to see, which only the PC can tell. */
		interface Located {
			kind: "located";
			request: string;
			paths: string[];
		}
		/** Her name, skin and face as the PC last told them, none of them before it ever did. */
		interface Look {
			name?: string;
			skin?: string;
			face?: string;
		}
		/** The names the user gave the machines, by id. */
		interface Machines {
			kind: "machines";
			machines: { [key: string]: string };
		}
		/** Changes made to a map, which brought it to `revision`, with the `batch` the page that made them named them by. */
		interface MapChanged {
			kind: "map_changed";
			map: string;
			revision: number;
			changes: (Add | Edit | Move | Remove)[];
			batch?: string;
		}
		/** A map as the list of maps shows it. */
		interface MapEntry {
			id: string;
			title: string;
			revision: number;
			updated: number;
			ideas: number;
			deleted?: number;
		}
		/** The mind maps, told when one is created, renamed or deleted. */
		interface Maps {
			kind: "maps";
			maps: MapEntry[];
		}
		/** The PC's tool matrix, as it last told it. */
		interface Matrix {
			kind: "matrix";
			matrix: Switches;
		}
		/** An idea and its branch put under another parent, or elsewhere among its siblings, at `index` as `Add` places it. */
		interface Move {
			op: "move";
			id: string;
			parent: string;
			index?: number;
		}
		/** An entry of the list a session keeps of what it set out to do. */
		interface Planned {
			subject: string;
			status: string;
			doing?: string;
		}
		/** The prompts waiting in a conversation, and whether the runner they wait for is late. */
		interface Queue {
			kind: "queue";
			conversation: string;
			items: Queued[];
			late: boolean;
		}
		/** A prompt waiting for its conversation's turn or its runner, as a client shows it. */
		interface Queued {
			id: number;
			text: string;
			images: number;
			held: boolean;
		}
		/** An idea deleted with its whole branch. */
		interface Remove {
			op: "remove";
			id: string;
		}
		/** The runners that are connected. */
		interface Runners {
			kind: "runners";
			runners: string[];
		}
		/** Transient instructions returned to the device which requested sign-in. */
		interface SignInStatus {
			kind: "sign_in_status";
			request: string;
			status: string;
			url?: string;
			code?: string;
		}
		/** The PC's tool matrix as the hub keeps it, with the time the PC told it, in seconds since 1970. */
		interface Switches {
			revision: number;
			off: string[];
			themes: Theme[];
			at: number;
		}
		/** The machine that holds a conversation stayed away: another one may resume it. */
		interface Takeover {
			kind: "takeover";
			conversation: string;
			runner: string;
		}
		interface Theme {
			id: string;
			title: string;
			items: Item[];
		}
		/** The size of a conversation after a turn, and whether it is large enough for the PWA to suggest a new one. */
		interface Usage {
			kind: "usage";
			conversation: string;
			context: number;
			heavy: boolean;
		}
		/** The conversation the PC's voice talks to, none when it is empty. */
		interface Voice {
			kind: "voice";
			conversation: string;
		}
		/** The idea of a mind map a conversation works on. */
		interface Work {
			map: string;
			idea: string;
			at: number;
		}
		/** The idea of a mind map a conversation works on, as its session said it or the user corrected it, none when `map` is empty. */
		interface Working {
			kind: "work";
			conversation: string;
			map: string;
			idea: string;
		}
		type Message = Hello | Changed | Deleted | Usage | Context | Voice | Located | Queue | Runners | SignInStatus | Accounts | Machines | Matrix | Appearance | Takeover | Event | Maps | MapChanged | Working | Dismissed | Error;
	}
	namespace FromClient {
		/** The user has the commands the running turn waits for go on in the background, and what waits for the turn go to it. */
		interface Background {
			kind: "background";
			conversation: string;
		}
		/** The user opened what fills the conversation's context. */
		interface Context {
			kind: "context";
			conversation: string;
		}
		/** The user deleted the conversation. */
		interface Delete {
			kind: "delete";
			conversation: string;
		}
		/** The user took the conversation out of the live view, which shows it again at its next turn. */
		interface Dismiss {
			kind: "dismiss";
			conversation: string;
		}
		/** An item dropped into the hub's page, as a browser describes it: never with its path. */
		interface Dropped {
			name: string;
			size?: number;
			modified?: number;
			folder?: boolean;
		}
		/** The user asked for the plan limits now. */
		interface Limits {
			kind: "limits";
		}
		/** Items dropped into the page, whose paths only the PC can tell. */
		interface Locate {
			kind: "locate";
			request: string;
			items: Dropped[];
		}
		/** The user flipped a switch of the PC's tool matrix, as `revision` of it showed it. */
		interface MatrixSet {
			kind: "matrix_set";
			path: string;
			on: boolean;
			revision?: number;
		}
		/** The user picked what the conversation's next turn runs with, its `account` empty when they left it as it is. */
		interface Model {
			kind: "model";
			conversation: string;
			model?: string;
			effort?: string;
			reviewer?: string;
			autocompact?: number;
			account?: string;
			release?: boolean;
		}
		/** The user handed the conversation to another machine. */
		interface Move {
			kind: "move";
			conversation: string;
			runner?: string;
		}
		/** The user named a machine, which an empty name gives its id back. */
		interface NameMachine {
			kind: "name_machine";
			machine: string;
			name: string;
		}
		/** A picture pasted into a prompt. */
		interface Picture {
			type: string;
			data: string;
			path?: string;
		}
		/** The user picked the account new conversations go to. */
		interface Prefer {
			kind: "prefer";
			account: string;
		}
		/** The user makes a sister session a conversation like the others, or a conversation a sister session. */
		interface Promote {
			kind: "promote";
			conversation: string;
		}
		/** A prompt for a conversation, a new one when `conversation` is empty, started on the `runner`, model and effort picked. */
		interface Prompt {
			kind: "prompt";
			conversation?: string;
			text?: string;
			images?: Picture[];
			runner?: string;
			model?: string;
			effort?: string;
			reviewer?: string;
			autocompact?: number;
		}
		interface Rename {
			kind: "rename";
			conversation: string;
			title: string;
		}
		/** The user had the conversation go on by itself once its plan's limit resets, at `at` in Unix seconds, or with 0 no more. */
		interface Resume {
			kind: "resume";
			conversation: string;
			at: number;
		}
		/** The user clicked the path of a picture, which the PC shows in File Explorer. */
		interface Reveal {
			kind: "reveal";
			path: string;
		}
		/** The user had what waits for the running turn go at once, which interrupts it. */
		interface SendNow {
			kind: "send_now";
			conversation: string;
		}
		interface SignIn {
			kind: "sign_in";
			runner: string;
			engine: string;
			name: string;
			code?: string;
		}
		/** The conversation whose replies the client says aloud, none when it is empty. */
		interface Speak {
			kind: "speak";
			conversation?: string;
		}
		/** The user stopped the conversation's turn. */
		interface Stop {
			kind: "stop";
			conversation: string;
		}
		/** The user took back the last clear of the conversation's context. */
		interface Unclear {
			kind: "unclear";
			conversation: string;
		}
		/** The user cancelled a prompt waiting in the conversation, by the number the hub gave it. */
		interface Unqueue {
			kind: "unqueue";
			conversation: string;
			id: number;
		}
		/** The user's answer to the permission request `request`, with the `answers` picked for a question. */
		interface Verdict {
			kind: "verdict";
			conversation: string;
			request: string;
			allowed: boolean;
			answers?: { [key: string]: string } | null;
		}
		/** The user has the PC's voice talk to this conversation, to none when it is empty. */
		interface Voice {
			kind: "voice";
			conversation: string;
		}
		/** The user said which idea of a mind map the conversation works on, none when `map` is empty. */
		interface Work {
			kind: "work";
			conversation: string;
			map?: string;
			idea?: string;
		}
		type Message = SignIn | Prompt | Speak | Unqueue | Verdict | Voice | Limits | Locate | Reveal | MatrixSet | Prefer | NameMachine | Stop | SendNow | Background | Delete | Rename | Move | Context | Unclear | Model | Resume | Promote | Work | Dismiss;
	}
}
