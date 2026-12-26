// @ts-check

import { EFFORTS, MODELS } from "./models.js";
import { state } from "./state.js";
import { $, PHONE, element } from "./dom.js";
import { ask, confirmAction } from "./dialog.js";
import { t } from "./i18n.js";
import { send } from "./hub.js";
import { notice, renderThread } from "./thread.js";
import { isBusy, renderBar, title } from "./conversations.js";
import { COMPACT_PRESETS } from "./context.js";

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

// The connected machines. A new conversation goes back to the preferred one as it connects again, unless the user picked another,
// or a model on it, which holds while it stays connected
export function setRunners(runners) {
	state.runners = runners;
	const held = runners.includes(state.picked) && (state.pickedByHand || state.draft.model || state.draft.effort);
	const machine = held ? state.picked : preferred() || "";
	if (machine === state.picked) return;
	state.picked = machine;
	state.pickedByHand = false;
	state.draft = { model: "", effort: "" };
}

function pick(machine) {
	state.picked = machine;
	state.pickedByHand = true;
	state.draft = { model: "", effort: "" };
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
	return machineRadios(current, async (machine) => {
		const asked = `${conversation.child ? `${t("sisterLeaves")} ` : ""}${t("moveConfirm", title(conversation), machineName(machine))}`;
		if (!conversation.runner || await confirmAction(asked, "moveConversation")) send({ kind: "move", conversation: conversation.id, runner: machine });
		else renderBar();
	}, isBusy(conversation.id));
}

const CHECK = "M5 12l5 5 9-10";
const CHEVRON = "M9 5l7 7-7 7";

function nameOf(alias, version) {
	return `${alias[0].toUpperCase()}${alias.slice(1)} ${version || ""}`.trimEnd();
}

// The model and effort of a conversation: those picked, else those its last turn answered with, as its pickers and the live view
// name them
export function chosen(conversation) {
	const place = state.places[conversation.id] || {};
	const runner = conversation.runner || state.picked;
	const catalogs = state.accounts.models?.[runner] || {};
	const names = state.accounts.by_runner?.[runner] || [];
	const preferred = names.includes(state.accounts.preferred) ? state.accounts.preferred : names[0];
	const account = names.includes(conversation.account) ? conversation.account : preferred;
	const chatgpt = Object.hasOwn(catalogs, account);
	const claude = !names.length || names.some((name) => !Object.hasOwn(catalogs, name));
	// A sister session on Claude Code takes none of ChatGPT's models
	const offered = conversation.child ? MODELS : [...new Set([...(claude ? MODELS : []), ...Object.values(catalogs).flat()])];
	// "claude-opus-5-5" names the model "opus", shown as "Opus 5.5"
	const told = place.model || state.contexts[conversation.id]?.model || "";
	// Moved to an account of the other provider, a conversation no longer runs the model of its last turn
	const left = names.includes(conversation.account) && !conversation.child && told.startsWith("claude-") === chatgpt;
	const placed = left ? "" : told;
	const [, family, version] = /^claude-([a-z]+)-(\d{1,2}(?:-\d{1,2})*)(?!\d)/.exec(placed) || [];
	const versions = state.accounts.versions?.[runner] || {};
	const named = (model) => MODELS.includes(model)
		? nameOf(model, model === family ? version.replaceAll("-", ".") : versions[model])
		: model.replace(/^gpt/, "GPT").replace(/-([a-z])([a-z]*)$/, (_, first, rest) => ` ${first.toUpperCase()}${rest}`);
	const effective = offered.includes(conversation.model) ? conversation.model : (chatgpt ? placed : family);
	const model = offered.includes(effective) ? effective : "";
	const codex = model ? !MODELS.includes(model) : chatgpt;
	const effort = (conversation.effort || place.effort) in EFFORTS ? conversation.effort || place.effort : "";
	const displayed = model || placed;
	const modelLabel = displayed ? named(displayed) : t("defaultModel");
	const effortLabel = effort ? t(EFFORTS[effort]) : t("defaultEffort");
	return { place, runner, chatgpt, offered, named, placed, model, effort, codex, modelLabel, effortLabel };
}

// A pick applies to the conversation's next turn. Without an id, it is the next new conversation, whose first prompt takes
// the pick along. One button opens a menu of the models, each opening its efforts and context windows beside it while hovered
export function modelPickers(conversation) {
	const { place, runner, chatgpt, offered, named, placed, model, effort, codex, modelLabel, effortLabel } = chosen(conversation);

	const menu = element("div", "model-menu");
	menu.popover = "auto";
	menu.dataset.conversation = conversation.id || "";
	/** @type {{model?: string, effort?: string, autocompact?: number} | null} What was picked in the menu, applied once it closes */
	let pending = null;
	// `changes` is what a click sets, among model, effort, autocompact and reviewer: the rest stays as it is
	const choose = (changes) => async () => {
		pending = null;
		if (changes.model && conversation.id && !conversation.child && !MODELS.includes(changes.model) !== chatgpt) {
			const provider = chatgpt ? "Claude" : "ChatGPT";
			if (!await confirmAction(t("providerConfirm", provider, named(changes.model)), "changeProvider")) return;
		}
		if (conversation.child) {
			// Its session restarts to take them, which stops what it does: nothing is asked when neither would change
			if ((changes.model ?? model) === model && (changes.effort ?? effort) === effort && (changes.autocompact ?? current) === current) return;
			if (!await confirmAction(t("restartSisterConfirm"), "restartSister")) return;
		}
		const picked = { model: conversation.model, effort: conversation.effort, ...changes };
		if (!("reviewer" in changes) && (picked.model ? !MODELS.includes(picked.model) : chatgpt)) picked.reviewer = conversation.reviewer || "";
		// Back to the default, what the last turn ran with no longer says what the next one will
		for (const key of ["model", "effort"]) if (key in changes && !changes[key]) place[key] = "";
		const autocompact = picked.autocompact ?? conversation.autocompact ?? 0;
		if (conversation.id && !send({ kind: "model", conversation: conversation.id, ...picked, autocompact })) notice(t("noConnection"));
		if (conversation.id) return;
		Object.assign(conversation, picked);
		if (!("reviewer" in picked)) delete conversation.reviewer;
		renderBar();
	};

	// Hovering a model opens its efforts and context windows beside it, a click on one picking the model with it
	const models = element("div", "menu-panel");
	const efforts = element("div", "menu-panel efforts");
	efforts.hidden = true;
	// A sister session runs with a model and an effort it was started with, which no default replaces
	const values = conversation.child && model ? offered : ["", ...offered];
	const levels = conversation.child && effort ? Object.keys(EFFORTS) : ["", ...Object.keys(EFFORTS)];
	const windowed = runner === "pc" || Boolean(conversation.child);
	const current = conversation.autocompact || 0;
	const sizes = COMPACT_PRESETS.some(([size]) => size === current) ? COMPACT_PRESETS : [...COMPACT_PRESETS, [current, `${current / 1000}K`]];
	const labelled = (value) => value ? `${MODELS.includes(value) ? "Claude" : "ChatGPT"} · ${named(value)}` : t("defaultModel");
	const rows = values.map((value) => {
		const row = menuItem(labelled(value), value === model, (event) => {
			if (PHONE.matches) {
				show(value);
				menu.dataset.step = "efforts";
			} else if (event.pointerType === "touch" && row.ariaExpanded !== "true") show(value);
			else pick({ model: value })();
		});
		row.append(svgIcon(CHEVRON, "chevron"));
		row.onpointerenter = (event) => event.pointerType === "mouse" && show(value);
		row.onfocus = () => row.matches(":focus-visible") && show(value);
		return row;
	});
	// Only the user closes the menu, so that several things are picked in one opening
	const pick = (changes) => () => {
		pending = { ...pending, ...changes };
		show(changes.model);
	};
	const show = (value) => {
		const held = { model, effort, autocompact: current, ...pending };
		const own = value === held.model;
		const row = rows[values.indexOf(value)];
		efforts.hidden = false;
		rows.forEach((each, at) => {
			each.ariaChecked = String(values[at] === held.model);
			each.ariaExpanded = String(each === row);
		});
		// The sheet of a phone shows one panel at a time and goes back by this row, which panels side by side do without
		const toModels = element("button", "menu-step back", labelled(value));
		toModels.type = "button";
		toModels.onclick = () => (menu.dataset.step = "");
		toModels.prepend(svgIcon(CHEVRON));
		efforts.replaceChildren(toModels, element("p", "menu-hint", t("effortHint")));
		efforts.append(...levels.map((level) =>
			menuItem(level ? t(EFFORTS[level]) : t("defaultEffort"), own && level === held.effort, pick({ model: value, effort: level }))));
		if (windowed && (value ? MODELS.includes(value) : !chatgpt)) {
			const chips = element("div", "menu-chips");
			chips.append(...sizes.map(([size, label]) => {
				const chip = element("button", "menu-chip", label || t("autoCompactAuto"));
				chip.type = "button";
				chip.setAttribute("role", "menuitemradio");
				chip.ariaChecked = String(own && size === held.autocompact);
				chip.onclick = pick({ model: value, autocompact: size });
				return chip;
			}));
			efforts.append(element("hr"), element("p", "menu-hint", t("autoCompactAt")), chips, element("p", "menu-hint", t("autoCompactPrice")));
		}
		const stacked = getComputedStyle(menu).flexDirection === "column";
		const offset = stacked ? "" : `${Math.max(0, Math.min(row.offsetTop, models.offsetHeight - efforts.offsetHeight))}px`;
		efforts.style.marginTop = offset;
	};
	models.append(...rows);
	menu.append(models, efforts);

	const button = element("button", "info model-button", `${modelLabel} · ${effortLabel}`);
	button.type = "button";
	button.ariaLabel = `${t("modelName")}: ${modelLabel}, ${t("effortName")}: ${effortLabel}`;
	button.title = placed || button.ariaLabel;
	button.popoverTargetElement = menu;
	button.disabled = Boolean(conversation.child) && codex;
	// Before the click that closes it acts, unlike `toggle`: a prompt that click sends goes with what was picked
	menu.onbeforetoggle = (event) => {
		if (event.newState !== "open" && pending) choose(pending)();
	};
	menu.ontoggle = (event) => {
		// The bar takes in what the hub told while the menu was open
		if (event.newState !== "open") return renderBar();
		menu.dataset.step = "";
		show(model);
		// Placed once its panels are there, whose widths keep it in the window
		placeMenu(menu, button);
	};
	if (!codex) return [button, menu];
	const reviewer = element("select", "info");
	reviewer.ariaLabel = reviewer.title = t("reviewer");
	for (const [value, label] of [["", t("defaultReview")], ["auto_review", "Auto"], ["user", t("manualReview")]]) {
		reviewer.append(new Option(label, value));
	}
	reviewer.value = conversation.reviewer || "";
	reviewer.onchange = () => choose({ reviewer: reviewer.value })();
	return [button, menu, reviewer];
}

// The popover sits in the top layer, out of the header that scrolls sideways on a phone: placed under its button by hand
export function placeMenu(menu, button) {
	if (PHONE.matches) return;
	const box = button.getBoundingClientRect();
	menu.style.top = `${box.bottom + 6}px`;
	menu.style.left = `${Math.max(8, Math.min(box.left, window.innerWidth - menu.offsetWidth - 8))}px`;
}

export function menuItem(label, checked, onClick) {
	const item = element("button", "menu-item", label);
	item.type = "button";
	item.setAttribute("role", "menuitemradio");
	item.ariaChecked = String(checked);
	item.append(svgIcon(CHECK, "check"));
	item.onclick = onClick;
	return item;
}

export function svgIcon(path, className = "") {
	const icon = document.createElementNS("http://www.w3.org/2000/svg", "svg");
	icon.setAttribute("class", className);
	icon.setAttribute("viewBox", "0 0 24 24");
	icon.setAttribute("aria-hidden", "true");
	const line = document.createElementNS("http://www.w3.org/2000/svg", "path");
	line.setAttribute("d", path);
	icon.append(line);
	return icon;
}

export function renderRunners() {
	const machines = [...new Set(["pc", "server", ...state.runners, ...Object.keys(state.machines)])];
	$("runners").replaceChildren(...machines.map((machine) =>
		element("span", state.runners.includes(machine) ? "chip on" : "chip", machineName(machine))));
	$("machines").replaceChildren(...machines.map(machineRow));
	if (dialog.open && !state.runners.includes(dialog.dataset.runner)) finishLogin(t("disconnected"));
}

function machineRow(machine) {
	const row = element("div", "machine-row");
	const online = state.runners.includes(machine);
	const name = machineName(machine);
	const heading = element("div", "machine-heading");
	const rename = element("button", "icon small");
	rename.title = rename.ariaLabel = t("renameMachine", machine);
	rename.append(svgIcon("M15 5l4 4M4 20l5-1L21 7a2.83 2.83 0 0 0-4-4L5 15z"));
	rename.onclick = async () => {
		const value = await ask(rename.title, name);
		if (value !== null && !send({ kind: "name_machine", machine, name: value })) notice(t("noConnection"));
	};
	heading.append(element("strong", online ? "chip on" : "chip", name), rename);
	if (name !== machine) heading.append(element("code", "", machine));

	const summary = element("div", "machine-summary");
	summary.append(heading);
	const models = state.accounts.models?.[machine] || {};
	const names = state.accounts.by_runner?.[machine] || [];
	const accounts = names.map((account) => {
		const provider = Object.hasOwn(models, account) ? "ChatGPT" : "Claude";
		return account === provider ? account : `${provider} (${account})`;
	});
	summary.append(element("div", "card-note", online ? accounts.join(" · ") || t("connected") : t("disconnected")));
	row.append(summary);
	if (online) {
		const add = element("button", "new", t("addAccount"));
		add.ariaLabel = t("addOn", name);
		add.onclick = () => addAccount(machine);
		row.append(add);
	} else if (machine !== "pc" && machine !== "server") {
		const forget = element("button", "new", t("forgetMachine"));
		forget.onclick = async () => {
			if (await confirmAction(t("confirmForget", name), "forgetDevice")) {
				send({ kind: "name_machine", machine, name: "" }) || notice(t("noConnection"));
			}
		};
		row.append(forget);
	}
	return row;
}

/** @type {HTMLDialogElement} */
const dialog = $("sign-in");
/** @type {Protocol.FromClient.SignIn | null} */
let login = null;

function addAccount(runner) {
	dialog.dataset.runner = runner;
	$("login-title").textContent = t("addOn", machineName(runner));
	const name = element("input");
	name.placeholder = name.ariaLabel = t("loginName");
	name.maxLength = 48;
	name.autocomplete = "off";
	const choices = element("div", "providers");
	for (const [engine, provider] of [["claude", "Claude"], ["codex", "ChatGPT"]]) {
		const button = element("button", "new", provider);
		button.onclick = () => {
			const account = name.value.trim() || provider;
			if (state.accounts.by_runner?.[runner]?.includes(account)) {
				$("login-status").textContent = t("loginDuplicate", account);
				name.focus();
				return;
			}
			login = { kind: "sign_in", engine, runner, name: account };
			if (!send(login)) return finishLogin(t("noConnection"));
			$("login-steps").replaceChildren();
			$("login-status").textContent = t("loginWait", provider);
		};
		choices.append(button);
	}
	$("login-steps").replaceChildren(name, choices);
	$("login-status").textContent = t("loginScope", machineName(runner));
	dialog.onclose = () => finishLogin("");
	dialog.showModal();
}

function finishLogin(status) {
	login = null;
	$("login-steps").replaceChildren();
	$("login-status").textContent = status;
}

export function signInStatus(message) {
	if (!login) return;
	if (message.status === "done") return finishLogin(t("loginDone", login.name, machineName(login.runner)));
	if (message.status === "busy") return finishLogin(t("loginBusy"));
	if (message.status !== "waiting") return finishLogin(t("loginFailed"));

	const url = URL.parse(message.url);
	if (url?.protocol !== "https:" || !["auth.openai.com", "chatgpt.com", "claude.ai", "console.anthropic.com", "platform.claude.com"].includes(url.host)) {
		return finishLogin(t("loginFailed"));
	}
	const link = element("a", "new", t("openProvider", login.engine === "codex" ? "ChatGPT" : "Claude"));
	link.href = url.href;
	link.target = "_blank";
	link.rel = "noopener noreferrer";
	const box = $("login-steps");
	$("login-status").textContent = "";
	box.replaceChildren(link);
	if (message.code) {
		box.append(element("p", "", t("deviceCode")), element("code", "", message.code));
		return;
	}

	const form = element("form");
	const code = element("input");
	code.type = "password";
	code.autocomplete = "off";
	code.placeholder = code.ariaLabel = t("loginCode");
	form.onsubmit = (event) => {
		event.preventDefault();
		if (!code.value.trim()) return;
		if (!send({ ...login, code: code.value.trim() })) return finishLogin(t("noConnection"));
		form.remove();
		$("login-status").textContent = t("loginWait", "Claude");
	};
	form.append(code, element("button", "", t("send")));
	box.append(element("p", "", t("pasteCode")), form);
}
