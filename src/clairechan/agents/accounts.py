""" The accounts her conversations run on, and the one a turn goes to: another one once an account nears its plan's limits. """
# Imports
import logging
import time
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from clairechan.claude_code import CONFIG
from clairechan.config import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
FILE: Path = APP_DATA / "accounts.toml"
""" One `[[account]]` table per account, with its `name` and the `config` folder it is logged in from.
Absent, the default account alone. """
DEFAULT: str = "default"
""" The account Claude Code uses without `CLAUDE_CONFIG_DIR`. """
SWITCH_AT: float = 0.9
""" How much of a window of its limits an account may use before the next conversation goes to another. """
REST_S: float = 3600.0
""" How long an account that hit its limits is left aside, since the limit's reset time is not always known. """


# Functions
def path_of(value: str | None) -> Path | None:
	""" The path a key of the file names, `~` being the user's folder, None when it names none. """
	return Path(value).expanduser() if value else None


# Classes
@dataclass(frozen=True)
class Account:
	name: str
	config: Path | None = None
	""" The folder Claude Code keeps this account's login and transcripts in, None for `CONFIG`. """

	@property
	def projects(self) -> Path:
		return (self.config or CONFIG) / "projects"


@dataclass
class Pool:
	""" The accounts, what each used of its limits as its sessions last told, and those left aside until a time. """
	accounts: list[Account]
	used: dict[str, float] = field(default_factory=dict[str, float])
	""" The fullest window of each account's limits, from 0 to 1, by its name. """
	resting: dict[str, float] = field(default_factory=dict[str, float])
	""" Until when, in `time.monotonic` seconds, each account that hit its limits is left aside. """

	@classmethod
	def load(cls, file: Path = FILE) -> Pool:
		""" The accounts of the file, or the default one alone. A file that cannot be read, or an account without a name,
		is logged and left out. """
		if not file.exists():
			return cls([Account(DEFAULT)])
		try:
			tables: list[dict[str, object]] = tomllib.loads(file.read_text(encoding="utf-8")).get("account", [])
		except (OSError, ValueError):
			LOG.exception("Cannot read %s: the default account alone is used", file)
			return cls([Account(DEFAULT)])
		accounts: list[Account] = []
		for table in tables:
			name, config = table.get("name"), table.get("config")
			if not isinstance(name, str) or not name:
				LOG.warning("An account of %s has no name, left out: %s", file, table)
				continue
			accounts.append(Account(name, path_of(config if isinstance(config, str) else None)))
		return cls(accounts or [Account(DEFAULT)])

	def find(self, name: str) -> Account:
		""" The account called `name`, or the first one when there is none of that name any more. """
		return next((account for account in self.accounts if account.name == name), self.accounts[0])

	def update(self, name: str, used: dict[str, float], *, allowed: bool, now: float | None = None) -> None:
		""" Records what a session of the account told of its limits. """
		self.used[name] = max(used.values(), default=0.0)
		if not allowed:
			self.exhaust(name, now)

	def exhaust(self, name: str, now: float | None = None) -> None:
		""" Leaves the account aside for `REST_S`: a turn of it failed on its limits. """
		self.resting[name] = (time.monotonic() if now is None else now) + REST_S

	def room(self, name: str, now: float | None = None) -> float:
		""" What is left of the account's fullest window, 0 while it rests. """
		if self.resting.get(name, 0.0) > (time.monotonic() if now is None else now):
			return 0.0
		return 1.0 - self.used.get(name, 0.0)

	def choose(self, current: str, now: float | None = None) -> Account:
		""" The account the next turn of a conversation on `current` goes to: the same one while it has room,
		otherwise the one with the most room left.

		>>> pool = Pool([Account("perso"), Account("pro")])
		>>> pool.update("perso", {"five_hour": 0.5, "seven_day": 0.2}, allowed=True)
		>>> pool.choose("perso").name
		'perso'
		>>> pool.update("perso", {"five_hour": 0.95}, allowed=True)
		>>> pool.choose("perso").name
		'pro'
		>>> pool.exhaust("pro", now=0.0)
		>>> pool.choose("perso", now=10.0).name
		'perso'
		"""
		own = self.find(current)
		if self.room(own.name, now) > 1.0 - SWITCH_AT:
			return own
		best = max(self.accounts, key=lambda account: self.room(account.name, now))
		return best if self.room(best.name, now) > self.room(own.name, now) else own

