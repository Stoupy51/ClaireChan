""" The accounts the runners' new conversations may go to, and the one the user picked for them, which the hub keeps. """
# Imports
from pathlib import Path
from typing import TYPE_CHECKING

from clairechan.claude_code import is_claude
from clairechan.hub import from_client, to_client
from clairechan.hub.store import Conversation
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Functions
def preferred_file(hub: Hub) -> Path:
	return hub.store.path.with_name("preferred_account.txt")


def read_preferred(hub: Hub) -> str:
	path = preferred_file(hub)
	return path.read_text(encoding="utf-8").strip() if path.exists() else ""


def listed(hub: Hub) -> to_client.Accounts:
	""" The accounts of the connected runners, each once, with the one the user picked. """
	catalogs = {runner: data for runner, data in hub.accounts.items() if data.models}
	return to_client.Accounts(
		names=sorted({name for data in hub.accounts.values() for name in data.names}), preferred=hub.preferred,
		by_runner={runner: data.names for runner, data in hub.accounts.items()},
		models={runner: data.models for runner, data in catalogs.items()},
		versions={runner: data.versions for runner, data in hub.accounts.items() if data.versions},
		labels={name: data.labels[name] for data in hub.accounts.values() for name in data.names if name in data.labels},
	)


def switch(hub: Hub, conversation: Conversation, message: from_client.Model) -> tuple[str, str]:
	""" Puts a conversation on the account picked, holds it on the one it has or lets go of it, for its caller to save.
	Returns the account picked, empty when its machine does not have it, and the model, empty when the account does not run it. """
	if message.release:
		conversation.account_picked = False
	offered, account = hub.accounts.get(conversation.runner), message.account
	if not offered or account not in offered.names:
		return "", message.model

	codex = account in offered.models
	if codex != (conversation.account in offered.models):
		hub.switched ^= {conversation.id}
	conversation.account, conversation.account_picked = account, True
	return account, "" if codex == is_claude(message.model) else message.model


def is_codex(hub: Hub, conversation: Conversation) -> bool:
	""" Whether the conversation is on a ChatGPT account of its machine. """
	offered = hub.accounts.get(conversation.runner)
	return bool(offered and conversation.account in offered.models)


def on_session(hub: Hub, conversation: Conversation, event: to_hub.Session) -> None:
	""" Keeps the session a conversation runs and its account, for the caller to save.
	An account picked during a turn stands until the turn ends, and a pick ends once a session tells another account. """
	conversation.session = event.session
	if event.account != conversation.account and not (conversation.account and conversation.id in hub.after_turn):
		conversation.account, conversation.account_picked = event.account, False


def changes_provider(hub: Hub, conversation: Conversation, runner: str) -> bool:
	""" Whether the prompt about to be sent goes to another provider than the last one: its account or its model was picked. """
	offered = hub.accounts.get(runner)
	if conversation.id in hub.switched:
		hub.switched.remove(conversation.id)
		return True
	return bool(offered and conversation.model and (conversation.account in offered.models) == is_claude(conversation.model))


async def on_accounts(hub: Hub, runner: str, message: to_hub.Accounts) -> None:
	""" Keeps the accounts a runner told as it connected, and has it start its new conversations on the one picked. """
	hub.accounts[runner] = message
	if hub.preferred:
		await hub.send_runner(runner, to_runner.Prefer(account=hub.preferred))
	await hub.broadcast(listed(hub))


async def prefer(hub: Hub, account: str) -> None:
	""" Keeps the account the user picked for new conversations, and tells every runner and client. """
	hub.preferred = account
	preferred_file(hub).write_text(account, encoding="utf-8")
	for runner in list(hub.runners):
		await hub.send_runner(runner, to_runner.Prefer(account=account))
	await hub.broadcast(listed(hub))

