""" The accounts the runners' new conversations may go to, and the one the user picked for them, which the hub keeps. """
# Imports
from pathlib import Path
from typing import TYPE_CHECKING

from clairechan.hub import to_client
from clairechan.hub_protocol import to_runner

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
	return to_client.Accounts(
		names=sorted({name for names in hub.accounts.values() for name in names}), preferred=hub.preferred,
		by_runner={name: names for name, names in hub.accounts.items() if hub.models.get(name)},
		models={runner: models for runner, models in hub.models.items() if models and runner in hub.runners},
	)


async def on_accounts(hub: Hub, runner: str, names: list[str]) -> None:
	""" Keeps the accounts a runner told as it connected, and has it start its new conversations on the one picked. """
	hub.accounts[runner] = names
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

