// @ts-check

import { state } from "./state.js";
import { $, element } from "./dom.js";
import { t } from "./i18n.js";
import { send } from "./hub.js";
import { notice, renderThread } from "./thread.js";
import { renderBar, title } from "./conversations.js";

// A machine by the name the hub's machines.toml gives it, its id otherwise
export function machineName(machine) {
	return state.machines[machine] || machine;
}

// A machine's badge, of a color of its own taken from its id: WSL runs on the PC, so it takes the PC's
export function machineBadge(machine) {
	const badge = element("span", "env", machineName(machine));
	const host = machine === "wsl" ? "pc" : machine;
	const hue = [...host].reduce((sum, letter) => (sum * 31 + letter.charCodeAt(0)) % 360, 7);
	badge.style.setProperty("--hue", hue);
	return badge;
}

// The machine a new conversation goes to unless the user picks another: the PC while it is connected, as the hub prefers
export function preferred() {
	return ["pc", "server", ...state.runners].find((machine) => state.runners.includes(machine));
}

// The machines as radio buttons, the connected ones and the one that holds the conversation, `current` checked.
// Each group has a name of its own, as the header's and the new conversation's cards show at once.
let radioGroups = 0;
function machineRadios(current, onPick, disabled) {
	const group = element("div", "machines");
	group.setAttribute("role", "radiogroup");
	group.setAttribute("aria-label", t("machineOf"));
	const name = `machine-${++radioGroups}`;
	for (const machine of new Set([...state.runners, current])) {
		const option = element("label", "machine");
		const input = element("input");
		input.type = "radio";
		input.name = name;
		input.checked = machine === current;
		input.disabled = disabled || !state.runners.includes(machine);
		input.onchange = () => onPick(machine);
		option.append(input, machineBadge(machine));
		if (!state.runners.includes(machine)) option.title = t("disconnected");
		group.append(option);
	}
	return group;
}

// The machine of a new conversation, the PC's by default
export function machinePicker() {
	if (!state.runners.length) return element("span", "info", t("noMachine"));
	return machineRadios(state.picked, pick);
}

// The connected machines, the one picked for a new conversation kept while it stays connected
export function setRunners(runners) {
	state.runners = runners;
	if (!runners.includes(state.picked)) state.picked = preferred() || "";
}

function pick(machine) {
	state.picked = machine;
	renderBar();
	renderThread();
}

// The machine of a new conversation, offered first on its empty page: one card per connected machine
export function machineCards() {
	const block = element("div", "launch");
	if (!state.runners.length) {
		block.append(element("div", "launch-title", t("noMachineHint")));
		return block;
	}
	block.append(element("div", "launch-title", t("whichMachine")));
	const cards = machineRadios(state.picked, pick);
	cards.classList.add("cards");
	block.append(cards);
	return block;
}

// The machine of a conversation, which moves it once it runs nothing: the new one starts a session told its history
export function machineMover(conversation) {
	if (!state.runners.length && !conversation.runner) return element("span", "info", t("noMachine"));
	const current = conversation.runner || preferred();
	if (state.runners.length === 1 && state.runners[0] === current) return machineBadge(current);
	return machineRadios(current, (machine) => {
		const asked = t("moveConfirm", title(conversation), machineName(machine));
		if (!conversation.runner || window.confirm(asked)) send({ kind: "move", conversation: conversation.id, runner: machine });
		else renderBar();
	}, state.busy.has(conversation.id));
}

const MODELS = ["opus", "sonnet", "fable", "haiku"];
const EFFORTS = ["low", "medium", "high", "xhigh", "max"];

// The model and effort of a conversation: those picked, else those its last turn answered with. A pick applies to its next turn.
// Without an id, it is the next new conversation, whose first prompt takes the pick along
export function modelPickers(conversation) {
	const place = state.places[conversation.id] || {};
	// Codex takes neither
	if (place.model && !place.model.startsWith("claude-")) return [element("span", "info", [place.model, place.effort].filter(Boolean).join(" · "))];
	// "claude-opus-5-5" names the model "opus", shown as "Opus 5.5"
	const [, family, version] = /^claude-([a-z]+)-(\d{1,2}(?:-\d{1,2})*)(?!\d)/.exec(place.model || "") || [];
	const named = (model) => [model[0].toUpperCase() + model.slice(1), model === family ? version.replaceAll("-", ".") : ""].join(" ").trim();
	const picker = (key, name, fallback, values, shown, label) => {
		const select = element("select", "info");
		select.ariaLabel = select.title = t(name);
		select.append(new Option(t(fallback), ""), ...values.map((value) => new Option(label(value), value)));
		select.value = values.includes(shown) ? shown : "";
		select.onchange = () => {
			const picked = { model: conversation.model, effort: conversation.effort, [key]: select.value };
			// Back to the default, what the last turn ran with no longer says what the next one will
			if (!select.value) place[key] = "";
			if (!conversation.id) Object.assign(conversation, picked);
			else if (!send({ kind: "model", conversation: conversation.id, ...picked })) notice(t("noConnection"));
		};
		return select;
	};
	return [
		picker("model", "modelName", "defaultModel", MODELS, conversation.model || family, named),
		picker("effort", "effortName", "defaultEffort", EFFORTS, conversation.effort || place.effort, (level) => level),
	];
}

export function renderRunners() {
	const machines = [...new Set(["pc", "server", ...state.runners])];
	const chips = () => machines.map((machine) => element("span", `chip${state.runners.includes(machine) ? " on" : ""}`, machineName(machine)));
	$("runners").replaceChildren(...chips());
	$("machines").replaceChildren(...machines.map(nameField));
}

// A machine's name in the settings, its id as the placeholder, which an emptied field gives back
function nameField(machine) {
	const input = element("input");
	input.type = "text";
	input.value = state.machines[machine] || "";
	input.placeholder = input.ariaLabel = input.title = machine;
	input.onchange = () => send({ kind: "name_machine", machine, name: input.value }) || notice(t("noConnection"));
	return input;
}
