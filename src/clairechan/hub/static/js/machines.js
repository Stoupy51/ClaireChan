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
const EFFORTS = { low: "effortLow", medium: "effortMedium", high: "effortHigh", xhigh: "effortXhigh", max: "effortMax" };
const CHECK = "M5 12l5 5 9-10";
const CHEVRON = "M9 5l7 7-7 7";

// The model and effort of a conversation: those picked, else those its last turn answered with. A pick applies to its next turn.
// Without an id, it is the next new conversation, whose first prompt takes the pick along.
// One button opens a menu of the models, whose Effort row opens the efforts beside it, as Claude Code's own picker does
export function modelPickers(conversation) {
	const place = state.places[conversation.id] || {};
	// Codex takes neither
	if (place.model && !place.model.startsWith("claude-")) return [element("span", "info", [place.model, place.effort].filter(Boolean).join(" · "))];
	// "claude-opus-5-5" names the model "opus", shown as "Opus 5.5"
	const [, family, version] = /^claude-([a-z]+)-(\d{1,2}(?:-\d{1,2})*)(?!\d)/.exec(place.model || "") || [];
	const named = (model) => [model[0].toUpperCase() + model.slice(1), model === family ? version.replaceAll("-", ".") : ""].join(" ").trim();
	const model = MODELS.includes(conversation.model || family) ? conversation.model || family : "";
	const effort = (conversation.effort || place.effort) in EFFORTS ? conversation.effort || place.effort : "";
	const modelLabel = model ? named(model) : t("defaultModel");
	const effortLabel = effort ? t(EFFORTS[effort]) : t("defaultEffort");

	const menu = element("div", "model-menu");
	menu.popover = "auto";
	const pick = (key, value) => () => {
		menu.hidePopover();
		const picked = { model: conversation.model, effort: conversation.effort, [key]: value };
		// Back to the default, what the last turn ran with no longer says what the next one will
		if (!value) place[key] = "";
		if (conversation.id && !send({ kind: "model", conversation: conversation.id, ...picked })) notice(t("noConnection"));
		if (conversation.id) return;
		Object.assign(conversation, picked);
		renderBar();
	};
	const models = element("div", "menu-panel");
	models.append(...["", ...MODELS].map((value) => menuItem(value ? named(value) : t("defaultModel"), value === model, pick("model", value))));
	const efforts = element("div", "menu-panel efforts");
	efforts.hidden = true;
	efforts.append(
		element("p", "menu-hint", t("effortHint")),
		...["", ...Object.keys(EFFORTS)].map((value) => menuItem(value ? t(EFFORTS[value]) : t("defaultEffort"), value === effort, pick("effort", value))),
	);
	const effortRow = element("button", "menu-item", t("effortName"));
	effortRow.type = "button";
	effortRow.ariaExpanded = "false";
	effortRow.append(element("span", "menu-value", effortLabel), svgIcon(CHEVRON));
	effortRow.onclick = () => {
		efforts.hidden = !efforts.hidden;
		effortRow.ariaExpanded = String(!efforts.hidden);
		placeMenu();
	};
	models.append(element("hr"), effortRow);
	menu.append(models, efforts);

	const button = element("button", "info model-button", `${modelLabel} · ${effortLabel}`);
	button.type = "button";
	button.ariaLabel = button.title = `${t("modelName")}, ${t("effortName")}`;
	button.popoverTargetElement = menu;
	// The popover sits in the top layer, out of the header that scrolls sideways on a phone: placed under its button by hand
	const placeMenu = () => {
		const box = button.getBoundingClientRect();
		menu.style.top = `${box.bottom + 6}px`;
		menu.style.left = `${Math.max(8, Math.min(box.left, window.innerWidth - menu.offsetWidth - 8))}px`;
	};
	menu.ontoggle = (event) => {
		if (event.newState === "open") placeMenu();
	};
	return [button, menu];
}

function menuItem(label, checked, onClick) {
	const item = element("button", "menu-item", label);
	item.type = "button";
	item.setAttribute("role", "menuitemradio");
	item.ariaChecked = String(checked);
	if (checked) item.append(svgIcon(CHECK));
	item.onclick = onClick;
	return item;
}

function svgIcon(path) {
	const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	icon.setAttribute("viewBox", "0 0 24 24");
	icon.setAttribute("aria-hidden", "true");
	const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
	line.setAttribute("d", path);
	icon.append(line);
	return icon;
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
