""" The background sessions of every Claude account: each account's folder has a daemon and a list of its own. """
# Imports
from dataclasses import dataclass
from pathlib import Path

from clairechan.claude_code import background
from clairechan.conversations import accounts


# Classes
@dataclass(frozen=True)
class Listed:
	""" A background session as `claude agents` lists it, with the folder of the account that lists it. """
	config: Path | None
	name: str
	waiting: bool
	""" Whether it waits for a permission. """
	awake: bool
	shell: bool = False
	""" Whether a command it left in the background still runs, its turn ended or not. """


# Functions
def listed(*, ended: bool = False) -> dict[str, Listed]:
	""" Every background session of the default login and of each Claude account's folder, by id: those that have a process,
	and the others too when `ended`. """
	pool = accounts.Pool.load(accounts.FILE)
	configs = dict.fromkeys([None, *(account.config for account in pool.accounts if account.engine == "claude")])
	rows_of = background.sessions if ended else background.live
	return {
		child_id: Listed(config, row.name or child_id, row.status == "waiting", background.awake(row), row.status == "shell")
		for config in configs for child_id, row in rows_of(config).items()
	}

