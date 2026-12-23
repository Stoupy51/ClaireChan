""" The background sessions of every Claude account: each account's folder has a daemon and a list of its own. """
# Imports
from dataclasses import dataclass
from pathlib import Path

from clairechan.claude_code import NO_WINDOW, background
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


# Functions
def listed(creationflags: int = NO_WINDOW, *, ended: bool = False) -> dict[str, Listed]:
	""" Every background session of the default login and of each Claude account's folder, by id.
	`ended` as `background.rows` takes it. """
	pool = accounts.Pool.load(accounts.FILE)
	configs = dict.fromkeys([None, *(account.config for account in pool.accounts if account.engine == "claude")])
	return {
		child_id: Listed(config, str(row.get("name") or child_id), row.get("status") == "waiting", background.awake(row))
		for config in configs for child_id, row in background.sessions(creationflags, config=config, ended=ended).items()
	}

