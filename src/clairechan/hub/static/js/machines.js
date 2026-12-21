// @ts-check

import { ADVISORS, EFFORTS, MODELS } from "./models.js";
import { state } from "./state.js";
import { $, PHONE, element } from "./dom.js";
import { ask, confirmAction } from "./dialog.js";
import { t } from "./i18n.js";
import { send } from "./hub.js";
import { notice, renderThread } from "./thread.js";
import { renderBar, title } from "./conversations.js";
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

// The connected machines, the one picked for a new conversation kept while it stays connected
export function setRunners(runners) {
	state.runners = runners;
	if (!runners.includes(state.picked)) {
		state.picked = preferred() || "";
		state.draft = { model: "", effort: "" };
	}
}

function pick(machine) {
	state.picked = machine;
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
		const asked = t("moveConfirm", title(conversation), machineName(machine));
		if (!conversation.runner || await confirmAction(asked, "moveConversation")) send({ kind: "move", conversation: conversation.id, runner: machine });
		else renderBar();
	}, state.busy.has(conversation.id));
}

const CHECK = "M5 12l5 5 9-10";
const CHEVRON = "M9 5l7 7-7 7";

function nameOf(alias, version) {
	return `${alias[0].toUpperCase()}${alias.slice(1)} ${version || ""}`.trimEnd();
}

// The model and effort of a conversation: those picked, else those its last turn answered with. A pick applies to its next turn.
// Without an id, it is the next new conversation, whose first prompt takes the pick along.
// One button opens a menu of the models, each opening its efforts and context windows beside it while hovered
export function modelPickers(conversation) {
	const place = state.places[conversation.id] || {};
	const runner = conversation.runner || state.picked;
	const catalogs = state.accounts.models?.[runner] || {};
	const names = state.accounts.by_runner?.[runner] || [];
	const preferred = names.includes(state.accounts.preferred) ? state.accounts.preferred : names[0];
	const account = names.includes(conversation.account) ? conversation.account : preferred;
	const chatgpt = Object.hasOwn(catalogs, account);
	const claude = !names.length || names.some((name) => !Object.hasOwn(catalogs, name));
	const offered = [...new Set([...(claude ? MODELS : []), ...Object.values(catalogs).flat()])];
	// "claude-opus-5-5" names the model "opus", shown as "Opus 5.5"
	const placed = place.model || state.contexts[conversation.id]?.model || "";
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

	const menu = element("div", "model-menu");
	menu.popover = "auto";
	menu.dataset.conversation = conversation.id || "";
	/** @type {{model: string, effort: string} | null} What the sheet holds until its last step, the advisor, is answered or it closes */
	let pending = null;
	// `changes` is what a click sets, among model, effort, autocompact, reviewer and advisor: the rest stays as it is
	const choose = (changes) => async () => {
		pending = null;
		if (menu.matches(":popover-open")) menu.hidePopover();
		if (changes.model && conversation.id && !conversation.child && !MODELS.includes(changes.model) !== chatgpt) {
			const provider = chatgpt ? "Claude" : "ChatGPT";
			if (!await confirmAction(t("providerConfirm", provider, named(changes.model)), "changeProvider")) return;
		}
		if (conversation.child) {
			const commands = [
				...("model" in changes && changes.model !== model ? [`/model ${changes.model || "default"}`] : []),
				...("effort" in changes ? [`/effort ${changes.effort || "auto"}`] : []),
			];
			if (!commands.every((text) => send({ kind: "prompt", conversation: conversation.id, text }))) notice(t("noConnection"));
			return;
		}
		const picked = { model: conversation.model, effort: conversation.effort, advisor: conversation.advisor || "", ...changes };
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

	// Hovering a model opens its efforts and context windows beside it, one click picking the model with them
	const models = element("div", "menu-panel");
	const efforts = element("div", "menu-panel efforts");
	efforts.hidden = true;
	const advisors = element("div", "menu-panel advisors");
	advisors.hidden = true;
	const values = ["", ...offered];
	const hasSubmenu = (value) => !conversation.child || value === model;
	const advisable = (value) => !conversation.child && (value ? MODELS.includes(value) : !chatgpt);
	const windowed = runner === "pc" && !conversation.child;
	const current = conversation.autocompact || 0;
	const sizes = COMPACT_PRESETS.some(([size]) => size === current) ? COMPACT_PRESETS : [...COMPACT_PRESETS, [current, `${current / 1000}K`]];
	const labelled = (value) => value ? `${MODELS.includes(value) ? "Claude" : "ChatGPT"} · ${named(value)}` : t("defaultModel");
	const advisorLabel = (advisor) => advisor ? nameOf(advisor, versions[advisor]) : t("advisorNone");
	// The sheet of a phone goes from one panel to another by these rows, which the panels side by side do without
	const stepRow = (step, label, back = false) => {
		const row = element("button", back ? "menu-step back" : "menu-step", label);
		row.type = "button";
		row.onclick = () => (menu.dataset.step = step);
		row[back ? "prepend" : "append"](svgIcon(CHEVRON));
		return row;
	};
	const rows = values.map((value) => {
		const row = menuItem(labelled(value), value === model, (event) => {
			if (PHONE.matches && hasSubmenu(value)) {
				show(value);
				menu.dataset.step = "efforts";
			} else if (event.pointerType === "touch" && hasSubmenu(value) && row.ariaExpanded !== "true") show(value);
			else choose({ model: value })();
		});
		row.append(svgIcon(CHEVRON, "chevron"));
		row.onpointerenter = (event) => event.pointerType === "mouse" && show(value);
		row.onfocus = () => row.matches(":focus-visible") && show(value);
		return row;
	});
	const show = (value) => {
		const own = value === model;
		const row = rows[values.indexOf(value)];
		efforts.hidden = !hasSubmenu(value);
		advisors.hidden = efforts.hidden || !advisable(value);
		rows.forEach((each) => { each.ariaExpanded = String(each === row && !efforts.hidden); });
		const toModels = stepRow("", labelled(value), true);
		toModels.onclick = () => {
			pending = null;
			menu.dataset.step = "";
		};
		// On a phone the advisor is the next question after the effort
		const takeEffort = (level) => PHONE.matches && advisable(value) ? () => {
			pending = { model: value, effort: level };
			menu.dataset.step = "advisors";
		} : choose({ model: value, effort: level });
		efforts.replaceChildren(toModels, element("p", "menu-hint", t("effortHint")));
		efforts.append(...["", ...Object.keys(EFFORTS)].map((level) =>
			menuItem(level ? t(EFFORTS[level]) : t("defaultEffort"), own && level === effort, takeEffort(level))));
		if (windowed && (value ? MODELS.includes(value) : !chatgpt)) {
			const chips = element("div", "menu-chips");
			chips.append(...sizes.map(([size, label]) => {
				const chip = element("button", "menu-chip", label || t("autoCompactAuto"));
				chip.type = "button";
				chip.setAttribute("role", "menuitemradio");
				chip.ariaChecked = String(own && size === current);
				chip.onclick = choose({ model: value, autocompact: size });
				return chip;
			}));
			efforts.append(element("hr"), element("p", "menu-hint", t("autoCompactAt")), chips);
		}
		const fromAdvisor = stepRow("", t("advisorName"), true);
		fromAdvisor.onclick = () => (menu.dataset.step = pending ? "efforts" : "");
		advisors.replaceChildren(fromAdvisor, element("p", "menu-hint", t("advisorHint")));
		advisors.append(...["", ...ADVISORS].map((advisor) =>
			menuItem(advisorLabel(advisor), (conversation.advisor || "") === advisor, () => choose({ ...pending, advisor })())));
		const stacked = getComputedStyle(menu).flexDirection === "column";
		const offset = stacked ? "" : `${Math.max(0, Math.min(row.offsetTop, models.offsetHeight - efforts.offsetHeight))}px`;
		efforts.style.marginTop = offset;
		advisors.style.marginTop = offset;
	};
	models.append(...rows);
	if (advisable(model)) models.append(stepRow("advisors", `${t("advisorName")}: ${advisorLabel(conversation.advisor || "")}`));
	menu.append(models, efforts, advisors);

	const button = element("button", "info model-button", `${modelLabel} · ${effortLabel}`);
	button.type = "button";
	button.ariaLabel = `${t("modelName")}: ${modelLabel}, ${t("effortName")}: ${effortLabel}`;
	button.title = placed || button.ariaLabel;
	button.popoverTargetElement = menu;
	button.disabled = Boolean(conversation.child) && codex;
	// The popover sits in the top layer, out of the header that scrolls sideways on a phone: placed under its button by hand
	const placeMenu = () => {
		if (PHONE.matches) return;
		const box = button.getBoundingClientRect();
		menu.style.top = `${box.bottom + 6}px`;
		menu.style.left = `${Math.max(8, Math.min(box.left, window.innerWidth - menu.offsetWidth - 8))}px`;
	};
	menu.ontoggle = (event) => {
		if (event.newState !== "open") {
			// Left on the advisor step, the model and effort still apply
			if (pending) choose(pending)();
			// The bar takes in what the hub told while the menu was open
			return renderBar();
		}
		menu.dataset.step = "";
		placeMenu();
		show(model);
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

function menuItem(label, checked, onClick) {
	const item = element("button", "menu-item", label);
	item.type = "button";
	item.setAttribute("role", "menuitemradio");
	item.ariaChecked = String(checked);
	if (checked) item.append(svgIcon(CHECK));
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
