""" The accounts her conversations run on, and the one a turn goes to: another one once an account nears its plan's limits. """
# Imports
import base64
import json
import logging
import re
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass, field
from itertools import chain
from pathlib import Path

import msgspec

from clairechan.claude_code import CONFIG, EFFORTS, MODELS, environment, is_claude, transcripts
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
FILE: Path = APP_DATA / "accounts.toml"
""" One `[[account]]` table per account, with its `name`, its `engine` (`claude` by default or `codex`), the `config` folder
it is logged in from and its `token_file`. Absent, the default account alone. """
DEFAULT: str = "default"
""" The account Claude Code uses without `CLAUDE_CONFIG_DIR`. """
SWITCH_AT: float = 0.9
""" How much of a window of its limits an account may use before the next conversation goes to another. """
REST_S: float = 3600.0
""" How long an account that hit its limits is left aside, since the limit's reset time is not always known. """
SHARED: tuple[str, ...] = ("rules", "skills", "memory", "hooks", "agents", "plugins")
""" The folders of `CONFIG` that each Claude account of its own folder links to, so all run with the same tools and memory. """
ENGINES: tuple[str, ...] = ("claude", "codex")
""" What can run a conversation. Remote control requires Claude Code. """


# Functions
def path_of(value: str) -> Path | None:
	""" The path a key of the file names, `~` being the user's folder, None when it names none. """
	return Path(value).expanduser() if value else None


# Classes
class Entry(msgspec.Struct, frozen=True):
	""" An `[[account]]` table of the file. """
	name: str = ""
	config: str = ""
	token_file: str = ""
	engine: str = "claude"
	reviewer: str = ""
	effort: str = ""


class AccountsFile(msgspec.Struct, frozen=True):
	""" What `accounts.toml` holds. """
	account: list[Entry] = []


@dataclass(frozen=True)
class Account:
	name: str
	config: Path | None = None
	""" The folder Claude Code keeps this account's login and transcripts in, None for `CONFIG`. """
	token: Path | None = None
	""" The file of its `claude setup-token` login, which outlasts the one of `config`: needed on a server nobody signs in to. """
	engine: str = "claude"
	""" What runs its conversations: `claude` (Claude Code) or `codex` (Codex, whose `config` is its `CODEX_HOME`). """
	reviewer: str = ""
	effort: str = ""

	@property
	def codex_models(self) -> list[str]:
		cache = (self.config or Path.home() / ".codex") / "models_cache.json"
		try:
			models: list[dict[str, str]] = json.loads(cache.read_text(encoding="utf-8")).get("models", [])
			return [model["slug"] for model in models if model.get("visibility") == "list" and model.get("slug")]
		except (OSError, ValueError, AttributeError, TypeError):
			return []

	def sister_model(self, requested: str) -> str:
		if requested != "astra":
			return requested

		versions = {
			tuple(map(int, match[1].split("."))): model for model in self.codex_models
			if (match := re.fullmatch(r"gpt-(\d+(?:\.\d+)*)-astra", model))
		}
		if not versions:
			raise ValueError("No Astra model in this account's Codex catalog. Specify an exact model ID.")
		return versions[max(versions)]

	@property
	def projects(self) -> Path:
		return (self.config or CONFIG) / "projects"

	@property
	def plan_label(self) -> str:
		if self.token:
			return ""

		try:
			if self.engine == "codex":
				path = (self.config or Path.home() / ".codex") / "auth.json"
				payload = json.loads(path.read_bytes())["tokens"]["id_token"].split(".")[1]
				claims = json.loads(base64.urlsafe_b64decode(payload + "==="))
				plan = claims["https://api.openai.com/auth"]["chatgpt_plan_type"]
				provider = "ChatGPT"
			else:
				path = (self.config or CONFIG) / ".credentials.json"
				plan = json.loads(path.read_bytes())["claudeAiOauth"]["subscriptionType"]
				provider = "Claude"
		except (OSError, ValueError, KeyError, IndexError, AttributeError, TypeError):
			return ""

		if not isinstance(plan, str) or not re.fullmatch(r"[a-zA-Z0-9 _-]{1,40}", plan):
			return ""
		return f"{provider} {plan.replace('_', ' ').title()}"

	def share_config(self) -> None:
		""" Gives a Claude account of its own folder the user's rules, skills, memory, hooks, agents and plugins as links, their
		CLAUDE.md as an import and a copy of their settings, refreshed at each start. Its login and transcripts stay its own. """
		if not self.config or self.engine != "claude" or self.config.resolve() == CONFIG.resolve():
			return
		self.config.mkdir(parents=True, exist_ok=True)
		for name in SHARED:
			link, target = self.config / name, CONFIG / name
			if not target.is_dir() or link.exists():
				continue
			# A symbolic link to a folder needs the developer mode on Windows, a junction does not
			if sys.platform != "win32":
				link.symlink_to(target, target_is_directory=True)
			elif subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)], capture_output=True, check=False).returncode:
				LOG.warning("Cannot link %s to %s: the account %s runs without it", link, target, self.name)

		if not (instructions := self.config / "CLAUDE.md").exists():
			instructions.write_text(f"@{(CONFIG / 'CLAUDE.md').as_posix()}\n", encoding="utf-8")
		if (settings := CONFIG / "settings.json").exists():
			shutil.copyfile(settings, self.config / "settings.json")


# The hub sets `preferred`, and what the sessions tell of their limits fills `used` and `resting`
@dataclass
class Pool:
	""" The accounts, what each used of its limits as its sessions last told, and those left aside until a time. """
	accounts: list[Account]
	preferred: str = ""
	""" The account the hub picked for new conversations, which still leave it once it nears its limits. Empty for the first. """
	used: dict[str, list[tuple[float, float]]] = field(default_factory=dict[str, list[tuple[float, float]]])
	""" How full each window of each account's limits is, from 0 to 1, and when it resets, in Unix seconds, by the account's name. """
	resting: dict[str, float] = field(default_factory=dict[str, float])
	""" Until when, in Unix seconds, each account that hit its limits is left aside. """
	refused: dict[str, str] = field(default_factory=dict[str, str])
	""" The last account that refused a turn of each conversation, by its id, until the user picks one again. """

	@classmethod
	def load(cls, file: Path = FILE) -> Pool:
		""" The accounts of the file, or the default one alone. A file that cannot be read, or an account without a name,
		is logged and left out. """
		if not file.exists():
			return cls([Account(DEFAULT)])
		try:
			entries = msgspec.toml.decode(file.read_bytes(), type=AccountsFile).account
		except (OSError, msgspec.DecodeError) as error:
			LOG.error("Cannot read %s, the default account alone is used: %s", file, error)
			return cls([Account(DEFAULT)])
		for entry in entries:
			if not entry.name:
				LOG.warning("An account of %s has no name, left out: %s", file, entry)

		accounts = [
			Account(
				entry.name, path_of(entry.config), path_of(entry.token_file), entry.engine, entry.reviewer,
				entry.effort if entry.effort in EFFORTS else "",
			)
			for entry in entries if entry.name
		]
		return cls(accounts or [Account(DEFAULT)])

	def share_config(self) -> Pool:
		""" Has each account share the user's config (`Account.share_config`), and returns the pool. """
		for account in self.accounts:
			account.share_config()
		return self

	def find(self, name: str) -> Account:
		""" The account called `name`, or the first one when there is none of that name any more. """
		return next((account for account in self.accounts if account.name == name), self.accounts[0])

	@property
	def catalogs(self) -> dict[str, list[str]]:
		""" An empty catalog still identifies a Codex account before its first download. """
		return {a.name: a.codex_models for a in self.accounts if a.engine == "codex"}

	@property
	def models(self) -> tuple[str, ...]:
		claude = MODELS if any(a.engine == "claude" for a in self.accounts) else ()
		return tuple(dict.fromkeys(chain(claude, *self.catalogs.values())))

	def for_sister(self, caller: str) -> Account:
		""" Where a sister session starts: on the account the hub picked when it is a Claude one, else on the caller's,
		unless that one nears its limits.

		>>> Pool([Account("pro"), Account("max")], preferred="max").for_sister("pro").name
		'max'
		>>> Pool([Account("pro"), Account("max")]).for_sister("max").name
		'max'
		"""
		claude = [account.name for account in self.accounts if account.engine == "claude"]
		return self.choose(self.preferred if self.preferred in claude else caller, engines=("claude",))

	@property
	def configs(self) -> list[Path | None]:
		""" The folder of each Claude account, the default login's always among them as None. """
		return list(dict.fromkeys([None, *(account.config for account in self.accounts if account.engine == "claude")]))

	@property
	def own_projects(self) -> list[Path]:
		""" The transcript folders of the Claude accounts that have their own, the default login's left out. """
		return list(dict.fromkeys(account.projects for account in self.accounts if account.engine == "claude" and account.config))

	def holder_of(self, session: str) -> Account:
		""" The Claude account whose folder holds the transcript of the session, the default login when none has it. """
		own = (account for account in self.accounts if account.engine == "claude" and account.config)
		return next((account for account in own if transcripts.sessions(session, account.projects)), Account(DEFAULT))

	def environment_of(self, session: str) -> dict[str, str]:
		""" The environment of a `claude` that resumes the session, on the account that holds it. """
		held = self.holder_of(session)
		return environment(held.config, held.token)

	def transcripts(self, session: str) -> list[Path]:
		""" The transcripts of a session on whichever Claude account ran it, the default login among them. """
		return [path for folder in (None, *self.own_projects) for path in transcripts.sessions(session, folder)]

	def pick(self, name: str, conversation: str) -> None:
		""" Forgets what was told of the limits of the account the user picks for a conversation, which may have reset since. """
		self.used.pop(name, None)
		self.resting.pop(name, None)
		self.refused.pop(conversation, None)

	def for_model(self, current: str, model: str, picked: str = "") -> Account:
		""" An explicit model selects its engine, keeping the account the user `picked` however full it is,
		else the current one while it has room. """
		held = next((account for account in self.accounts if account.name == picked), None)
		account = held or self.find(current)
		engine = ("claude" if is_claude(model) else "codex") if model else account.engine
		if account.engine == engine and (held or engine == "codex"):
			return account
		if not any(entry.engine == engine for entry in self.accounts):
			raise ValueError(f"No {engine} account is available")
		return self.choose(current, engines=(engine,))

	def update(self, name: str, used: dict[str, float], resets: dict[str, int], *, allowed: bool) -> None:
		""" Records what a session of the account told of its limits, by window. """
		self.used[name] = [(share, resets.get(window, float("inf"))) for window, share in used.items()]
		if not allowed:
			self.exhaust(name)

	def exhaust(self, name: str, conversation: str = "", reset: int = 0) -> None:
		""" Leaves the account aside until its limits reset, for `REST_S` at most: it is at them, or refused a turn of the
		`conversation` when one is given. `reset` is what the refusal told of it, 0 to go by the windows nearly full. """
		now = time.time()
		ends = [reset] if reset else [end for share, end in self.used.get(name, []) if share > SWITCH_AT]
		self.resting[name] = min([now + REST_S, *(end for end in ends if end > now)])
		if conversation:
			self.refused[conversation] = name

	def room(self, name: str) -> float:
		""" What is left of the account's fullest window, 0 while it rests. A window counts until it resets. """
		windows = [(1.0, self.resting.get(name, 0.0)), *self.used.get(name, [])]
		return 1.0 - max((share for share, end in windows if end > time.time()), default=0.0)

	def choose(self, current: str, engines: tuple[str, ...] = ENGINES) -> Account:
		""" Where the next turn on `current` goes, of `engines`: there with room left, else its engine's roomiest, else the roomiest.

		>>> pool = Pool([Account("perso"), Account("codex", engine="codex"), Account("pro")])
		>>> pool.update("perso", {"five_hour": 0.95, "seven_day": 0.2}, {"five_hour": 1_000_000_000}, allowed=True)
		>>> pool.choose("perso").name
		'perso'
		>>> pool.update("perso", {"five_hour": 0.95}, {}, allowed=True)
		>>> pool.choose("perso").name, pool.choose("perso", engines=("codex",)).name
		('pro', 'codex')
		>>> pool.exhaust("pro")
		>>> pool.choose("perso").name, pool.choose("perso", engines=("claude",)).name
		('codex', 'perso')
		>>> Pool([Account("codex", engine="codex")]).choose("codex", engines=("claude",)).name
		'default'
		"""
		# Without an account of these engines, Claude Code's own login, never another engine's folder
		candidates = [account for account in self.accounts if account.engine in engines] or [Account(DEFAULT)]
		own = next((account for account in candidates if account.name == current), None)
		if own and self.room(own.name) > 1.0 - SWITCH_AT:
			return own
		engine = own.engine if own else self.find(current).engine
		roomy = [account for account in candidates if self.room(account.name) > 1.0 - SWITCH_AT]
		if same := [account for account in roomy if account.engine == engine]:
			return max(same, key=lambda account: self.room(account.name))
		best = max(candidates, key=lambda account: self.room(account.name))
		return best if not own or self.room(best.name) > self.room(own.name) else own

