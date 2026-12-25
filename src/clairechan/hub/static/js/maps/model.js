// @ts-check

import { post, sent, unsent } from "./outbox.js";

// The open map as the page edits it: each change is shown at once, sent to the hub in order, and undone by its inverse.
// The hub makes the same changes in `store/maps.py`, and refuses those it cannot make: the page then reads the map again

/** @typedef {Protocol.ToClient.Idea} Idea */
/** @typedef {Protocol.ToClient.Add | Protocol.ToClient.Edit | Protocol.ToClient.Move | Protocol.ToClient.Remove} Change */

// Those of `BRANCH_COLORS` in `store/maps.py`, in the same order, which picks the same color for a new branch of the root
const BRANCH_COLORS = ["blue", "purple", "pink", "red", "orange", "yellow", "lime", "green", "teal", "sky"];
// The fields an edit changes, each with the value the hub leaves out of an idea
const BLANK = {
	title: "", collapsed: false, color: "", shape: "", side: "", note: "", image: "", width: 0, icons: "", boundary: "", at: null,
	task: "", due: "", comments: [], files: [], links: [], theme: "", line: "", font: "",
};
const FIELDS = Object.keys(BLANK);

export const map = {
	id: "",
	revision: 0,
	root: "",
	/** @type {Map<string, Idea>} */
	ideas: new Map(),
	/** @type {Map<string, string[]>} */
	children: new Map(),
	/** @type {{ forward: Change[], backward: Change[] }[]} */
	undo: [],
	/** @type {{ forward: Change[], backward: Change[] }[]} */
	redo: [],
	// Whether the page shows a version of the map's history, read only, rather than the map as it is
	past: false,
	// The folded ideas a presentation shows unfolded, without changing the map
	opened: new Set(),
	// Called after every change the page shows, its own or another device's
	changed: () => {},
	// Called when the page missed a change: the map is read again
	stale: () => {},
};

// The hub leaves out of an idea the fields that hold their default, which the page reads as strings and lists
/** @param {Idea} idea @returns {Idea} */
const whole = (idea) => ({ ...BLANK, ...idea });

/** @typedef {Pick<typeof map, "root" | "ideas" | "children" | "opened">} Tree */

/**
 * The tree of a map's ideas, given parents first and siblings in their order
 * @param {Idea[]} ideas
 * @returns {Tree}
 */
export function treeOf(ideas) {
	/** @type {Tree} */
	const tree = { root: ideas[0]?.id || "", ideas: new Map(), children: new Map(), opened: new Set() };
	for (const idea of ideas) {
		tree.ideas.set(idea.id, whole(idea));
		if (idea.parent) tree.children.set(idea.parent, [...(tree.children.get(idea.parent) || []), idea.id]);
	}
	return tree;
}

/** @param {Idea[]} ideas */
export function show(id, revision, ideas) {
	Object.assign(map, { id, revision, ...treeOf(ideas), opened: map.opened });
}

// Makes again, on the map just read, the changes of this device the hub may not have yet
export function replay() {
	for (const change of unsent(map.id).flatMap(({ changes }) => changes)) if (fits(change)) apply(change);
}

export const siblings = (id) => map.children.get(id) || (map.children.set(id, []), map.children.get(id));

/**
 * What tells about the ideas of a tree, by their id
 * @param {Tree} tree
 */
export function reader(tree) {
	const idea = (/** @type {string} */ id) => tree.ideas.get(id);
	const kids = (/** @type {string} */ id) => tree.children.get(id) || [];
	// The ideas above one, from its parent to the root
	const above = (/** @type {string} */ id) => {
		const parents = [];
		for (let parent = idea(id).parent; parent; parent = idea(parent).parent) parents.push(parent);
		return parents;
	};
	return {
		idea, kids, above,
		depth: (/** @type {string} */ id) => above(id).length,
		shown: (/** @type {string} */ id) => (idea(id).collapsed && id !== tree.root && !tree.opened.has(id) ? [] : kids(id)),
		isFloating: (/** @type {string} */ id) => Boolean(idea(id).at) && idea(id).parent === tree.root,
	};
}

export const { idea, kids, above, depth, shown, isFloating } = reader(map);

// The idea, then everything below it, depth first
export function branch(id) {
	return [id, ...kids(id).flatMap(branch)];
}

export function newId() {
	return crypto.randomUUID().replaceAll("-", "");
}

// Makes changes as one step of the undo history, and sends them
/** @param {Change[]} changes */
export function commit(changes) {
	if (!changes.length || map.past) return;
	const step = run(changes);
	map.undo.push(step);
	map.redo = [];
	send(step.forward);
}

// The same new values for the fields of each idea, as one step
/** @param {string[]} ids @param {Partial<Idea>} fields */
export function editAll(ids, fields) {
	commit(ids.map((id) => ({ op: "edit", id, ...fields })));
}

export function undo() {
	const step = map.undo.pop();
	if (!step) return;
	const back = run(step.backward);
	map.redo.push({ forward: step.forward, backward: back.forward });
	send(back.forward);
}

export function redo() {
	const step = map.redo.pop();
	if (!step) return;
	const again = run(step.forward);
	map.undo.push(again);
	send(again.forward);
}

/** @param {Change[]} changes */
function send(changes) {
	if (changes.length) post({ map: map.id, batch: newId(), changes });
}

/** @param {Change[]} changes */
function run(changes) {
	const forward = [];
	const backward = [];
	for (const change of changes) {
		// What an undo takes back may have been deleted since by another device
		if (!fits(change)) continue;
		backward.unshift(...inverse(change));
		forward.push(apply(change));
	}
	map.changed();
	return { forward, backward };
}

// A change of any device, this one's echo included, which brought the map to `revision`
/** @param {Protocol.ToClient.MapChanged} message */
export function received(message) {
	if (message.map !== map.id || map.past || message.revision <= map.revision) return;
	const own = sent.has(message.batch);
	if (message.revision !== map.revision + 1 || !(own || message.changes.every(taken))) {
		map.stale();
		return;
	}
	map.revision = message.revision;
	if (!own) map.changed();
}

// Makes a change of another device, and says whether the map could take it
/** @param {Change} change */
function taken(change) {
	if (!fits(change)) return false;
	apply(change);
	return true;
}

// The changes that make the open map `ideas`, given parents first and siblings in their order, as a version of its history
// is: each idea goes to its place in turn, so the siblings placed before it already hold the places before its own
/** @param {Idea[]} ideas @returns {Change[]} */
export function changesTo(ideas) {
	const children = new Map([...map.children].map(([id, list]) => [id, [...list]]));
	const parents = new Map([...map.ideas.values()].map((each) => [each.id, each.parent]));
	const placed = new Map();
	/** @type {Change[]} */
	const changes = [];
	for (const wanted of ideas) {
		const now = idea(wanted.id);
		if (wanted.parent) {
			const index = placed.get(wanted.parent) ?? 0;
			placed.set(wanted.parent, index + 1);
			const list = children.get(wanted.parent) ?? children.set(wanted.parent, []).get(wanted.parent);
			const inPlace = now && parents.get(wanted.id) === wanted.parent && list[index] === wanted.id;
			if (!inPlace && now) {
				const old = children.get(parents.get(wanted.id));
				old.splice(old.indexOf(wanted.id), 1);
				changes.push({ op: "move", id: wanted.id, parent: wanted.parent, index });
			} else if (!inPlace) changes.push({ op: "add", idea: wanted, index });
			if (!inPlace) list.splice(index, 0, wanted.id);
			parents.set(wanted.id, wanted.parent);
		}
		const fields = FIELDS.filter((field) => now && JSON.stringify(wanted[field] ?? BLANK[field]) !== JSON.stringify(now[field] ?? BLANK[field]));
		if (fields.length) changes.push({ op: "edit", id: wanted.id, ...Object.fromEntries(fields.map((field) => [field, wanted[field] ?? BLANK[field]])) });
	}
	const kept = new Set(ideas.map((each) => each.id));
	return [...changes, ...[...map.ideas.keys()].filter((id) => !kept.has(id) && kept.has(parents.get(id))).map((id) => ({ op: /** @type {const} */ ("remove"), id }))];
}

// Whether the map can take a change, as `Tree.apply` checks it on the hub
/** @param {Change} change */
function fits(change) {
	switch (change.op) {
		case "add":
			return !map.ideas.has(change.idea.id) && map.ideas.has(change.idea.parent);
		case "edit":
			return map.ideas.has(change.id);
		case "move":
			return map.ideas.has(change.id) && map.ideas.has(change.parent) && change.id !== map.root && ![change.parent, ...above(change.parent)].includes(change.id);
		case "remove":
			return map.ideas.has(change.id) && change.id !== map.root;
	}
}

// What takes a change back, read before it is made
/** @param {Change} change @returns {Change[]} */
function inverse(change) {
	switch (change.op) {
		case "add":
			return [{ op: "remove", id: change.idea.id }];
		case "remove": {
			const index = siblings(idea(change.id).parent).indexOf(change.id);
			return branch(change.id).map((id, order) => ({ op: "add", idea: idea(id), index: order ? -1 : index }));
		}
		case "move":
			return [{ op: "move", id: change.id, parent: idea(change.id).parent, index: siblings(idea(change.id).parent).indexOf(change.id) }];
		case "edit": {
			const before = idea(change.id);
			return [{ op: "edit", id: change.id, ...Object.fromEntries(FIELDS.filter((field) => field in change).map((field) => [field, before[field] ?? BLANK[field]])) }];
		}
	}
}

// Makes a change as the hub does, and gives it back as made
/** @param {Change} change @returns {Change} */
function apply(change) {
	switch (change.op) {
		case "add":
			map.ideas.set(change.idea.id, whole(change.idea));
			place(change.idea.id, change.idea.parent, change.index ?? -1);
			return { ...change, idea: idea(change.idea.id) };
		case "edit": {
			const fields = Object.fromEntries(FIELDS.filter((field) => field in change).map((field) => [field, change[field]]));
			map.ideas.set(change.id, { ...idea(change.id), ...fields });
			paint(change.id);
			return "color" in change ? { ...change, color: idea(change.id).color } : change;
		}
		case "move": {
			const old = siblings(idea(change.id).parent);
			old.splice(old.indexOf(change.id), 1);
			map.ideas.set(change.id, { ...idea(change.id), parent: change.parent });
			place(change.id, change.parent, change.index ?? -1);
			return change;
		}
		case "remove": {
			const old = siblings(idea(change.id).parent);
			old.splice(old.indexOf(change.id), 1);
			for (const id of branch(change.id)) {
				map.ideas.delete(id);
				map.children.delete(id);
			}
			return change;
		}
	}
}

function place(id, parent, index) {
	const list = siblings(parent);
	list.splice(index < 0 ? list.length : index, 0, id);
	paint(id);
}

function paint(id) {
	const { color, parent } = idea(id);
	if (color || parent !== map.root) return;
	const used = siblings(parent).map((sibling) => idea(sibling).color);
	const count = (name) => used.filter((each) => each === name).length;
	const least = BRANCH_COLORS.reduce((best, name) => (count(name) < count(best) ? name : best));
	map.ideas.set(id, { ...idea(id), color: least });
}

