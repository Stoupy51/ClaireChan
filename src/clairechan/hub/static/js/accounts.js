// @ts-check

import { state } from "./state.js";
import { element } from "./dom.js";
import { confirmAction } from "./dialog.js";
import { t } from "./i18n.js";
import { send } from "./hub.js";
import { notice } from "./thread.js";
import { renderBar } from "./conversations.js";
import { menuItem, placeMenu, svgIcon } from "./machines.js";
import { accountLabel, compact, usedOf } from "./usage.js";

const PIN = "M9 3h6v6l3 4v2H6v-2l3-4zM12 15v6";
// Tokens of context past which starting a session again on another account is worth a word about its cost
const LARGE_CONTEXT = 100_000;

// The account a conversation runs on: a button that picks another, holds it there or lets go of it, where its machine
// has several, with a pin while the user's pick holds, and its name alone elsewhere
export function accountPicker(conversation) {
	const names = state.accounts.by_runner?.[conversation.runner] || [];
	const label = accountLabel(conversation.account, names);
	if (names.length < 2) return [element("span", "info account", label)];

	const menu = element("div", "model-menu account-menu");
	menu.popover = "auto";
	menu.dataset.conversation = conversation.id;
	menu.dataset.step = "";
	const row = (name) => {
		const item = menuItem(accountLabel(name, names), name === conversation.account, () => {
			menu.hidePopover();
			switchAccount(conversation, name, accountLabel(name, names));
		});
		item.lastChild.before(element("span", "menu-note", usedOf(name)));
		return item;
	};

	const button = element("button", "info account-button", label);
	button.type = "button";
	button.ariaLabel = button.title = t(conversation.account_picked ? "accountHeld" : "accountOf", label);
	if (conversation.account_picked) button.prepend(svgIcon(PIN, "pin"));
	button.popoverTargetElement = menu;
	menu.ontoggle = (event) => {
		if (event.newState !== "open") return renderBar();
		// Filled as it opens: the bar is not drawn again when an account's limits change
		const panel = element("div", "menu-panel");
		panel.append(element("p", "menu-hint", t(conversation.account_picked ? "accountHeldHint" : "accountHint", label)), ...names.map(row));
		menu.replaceChildren(panel);
		placeMenu(menu, button);
	};
	return [button, menu];
}

async function switchAccount(conversation, account, label) {
	const release = account === conversation.account && conversation.account_picked;
	const codex = state.accounts.models?.[conversation.runner] || {};
	const chatgpt = Object.hasOwn(codex, account);
	if (conversation.child) {
		if (account === conversation.account) return;
		// Started again on that account, which reads its whole context without the cache: said first when that is a lot,
		// and when no machine measured it
		const known = state.contexts[conversation.id];
		const large = known && known.used >= LARGE_CONTEXT ? t("uncachedContext", compact.format(known.used)) : "";
		const cost = known ? large : t("uncachedUnknown");
		const asked = chatgpt ? `${t("sisterLeaves")} ${t("providerConfirm", "ChatGPT", label)}` : `${t("accountSister", label)} ${cost}`;
		if (!await confirmAction(asked, chatgpt ? "changeProvider" : "restartSister")) return;
	} else if (chatgpt !== Object.hasOwn(codex, conversation.account)) {
		if (!await confirmAction(t("providerConfirm", chatgpt ? "ChatGPT" : "Claude", label), "changeProvider")) return;
	}
	const { model, effort, reviewer, autocompact } = conversation;
	const picked = release ? { release } : { account };
	if (!send({ kind: "model", conversation: conversation.id, model, effort, reviewer, autocompact, ...picked })) notice(t("noConnection"));
}
