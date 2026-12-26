""" The child sessions she starts with `claude --bg`, which the user reads in their Code list and writes to from the hub,
and the end of their work. """
# Imports
import logging
import threading
import time
from pathlib import Path

import msgspec
import stouputils as stp
from PySide6.QtCore import QObject, Signal

from clairechan.claude_code import background, environment, run, trust
from clairechan.config import Config
from clairechan.conversations import accounts
from clairechan.face.actions.agents import ending, service as agents
from clairechan.face.actions.agents.asked import lower_priority
from clairechan.hub_protocol import sister_asks, to_hub
from clairechan.hub_protocol.sister_jobs import CHANGING, listed
from clairechan.hub_protocol.sisters import News
from clairechan.i18n import tr
from clairechan.link import to_core
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
SISTER_COMPACT_WINDOW: int = 400_000
""" Tokens a sister session fills before it compacts, when her start names none: its jobs are long and complex. """
POLL_S: int = 3
SHORT_JOB_S: int = 60
""" A child that never shows as working is done once it has been idle this long. """
RESCAN_S: int = 30
""" How often every background session is read again, to follow those that work while nobody watches them. """
WAITING: Path = APP_DATA / "children.json"
""" Each child not done yet, by its id, as a `Followed` for the face that starts again to keep watching them.
An older file gives the name alone. """


# Classes
class Followed(msgspec.Struct, frozen=True):
	""" A child not done yet: its name, whether the user drives it, and whether its end wakes her. """
	name: str
	quiet: bool = False
	wake: bool = False
	config: str = ""
	""" The folder of the Claude account it runs on, empty for the default login. """
	dream: bool = False


class Children(QObject):
	finished = Signal(object)
	""" A child's turn ended: its `Ending`. """
	changed = Signal(object)
	""" What a child did since it was last told, as a `to_core.Child`: the hub shows it among the conversations. """
	asks = Signal(str, object)
	""" A child, by its name, waits on a new request: its `to_hub.Asked`. """
	refused = Signal(str, str)
	""" A child did not take what the hub asked of it, with its conversation on the hub and why. """
	dreaming = Signal()
	""" The dream of the shared memory is now watched: it runs. """
	written = Signal(str)
	""" What a child writes to the assistant the user talks to. """

	def __init__(self) -> None:
		super().__init__()
		self.waiting: dict[str, str] = {}
		""" The children not done yet, by id, with their name. """
		self.configs: dict[str, Path | None] = {}
		""" The folder of the account of each child in `waiting`, as `Followed.config` records it. """
		self.quiet: set[str] = set()
		""" The children the user drives, such as one followed again because it works while nobody watched or one they wrote to:
		their end is not announced, and she learns it with her next turn. The hub shows their turn all the same. """
		self.waking: set[str] = set()
		""" The children she asked to be woken for. """
		self.dreams: set[str] = set()
		self.unfollowed: dict[str, int] = {}
		""" How many times each child stopped being watched before its end: a watch started before the last one ends silently. """
		self.lock = threading.Lock()
		self.tools_url = ""
		""" Where the tools a child may use are served, set at startup. """
		self.hub_servers: dict[str, dict[str, str]] = {}
		""" The hub's MCP servers a child takes too, such as the mind maps', set at startup. """
		self.denied: list[str] = []
		""" The rules that deny the MCP servers and tools the tool matrix switched off, as the core last told them. """

	def start(
		self, name: str, brief: str, folder: str, model: str = "", effort: str = "", context: int = 0, *,
		wake: bool = False, account: str = "", dream: bool = False,
	) -> str:
		""" Starts the child in `folder` and has it watched. Never `claude stop` it: that removes it from the user's list.

		Args:
			model:   As `claude --model` takes it, empty for the default one.
			effort:  As `claude --effort` takes it, empty for the default one.
			context: Tokens the child fills before it compacts, 0 for `SISTER_COMPACT_WINDOW`.
			wake:    Whether its end starts a turn of hers. The user is told it either way, and she learns it at her next turn.
			account: The Claude account it runs on, as `accounts.toml` names it, empty for the default login.
		"""
		login = next(
			(entry for entry in accounts.Pool.load(accounts.FILE).accounts if entry.name == account and entry.engine == "claude"),
			accounts.Account(accounts.DEFAULT),
		)
		path = Path(folder).resolve()
		trusted = any(path.is_relative_to(root) for root in Config.load().trusted_folders)
		trust.prepare(login.config, *([path] if trusted else []))
		choice = [*(["--model", model] if model else []), *(["--effort", effort] if effort else [])]
		variables = environment(login.config, login.token, folder)
		result = run("--bg", "-n", name, *choice, *self.options(context, folder), "--", brief, cwd=folder, env=variables)
		if not (child_id := background.started_id(result.stdout)):
			failure = f"{result.stdout} {result.stderr}"
			return tr(f"The sister session did not start: {failure}", f"La session sœur n'a pas démarré : {failure}")
		lower_priority(child_id)
		self.follow(child_id, name, config=login.config, wake=wake, dream=dream)
		told = (
			tr("Its end wakes you with its report.", "Sa fin te réveillera avec son rapport.") if wake
			else tr(
				"The user is told its end, and their assistant at its next turn.",
				"L'utilisateur est prévenu de sa fin, et son assistante à son prochain tour.",
			)
		)
		return tr(
			f"Sister session {name} ({child_id}) started, the user reads it in the Code list. {told}",
			f"Session sœur {name} ({child_id}) lancée, l'utilisateur la lit dans sa liste Code. {told}",
		)

	def options(self, context: int, folder: str) -> list[str]:
		""" The options of `claude --bg` that give a child its settings and the tools it may use.

		Args:
			context: Tokens the child fills before it compacts, 0 for `SISTER_COMPACT_WINDOW`.
		"""
		# Each account's folder has its own daemon, which ignores this process's environment: its settings give the child these
		variables = environment(folder=folder)
		settings: dict[str, object] = {
			"env": {key: variables[key] for key in ("PATH", "UV_NO_SYNC") if key in variables},
			"autoCompactWindow": context or SISTER_COMPACT_WINDOW,
			**sister_asks.settings(),
		}
		servers = {"clairechan": {"type": "http", "url": self.tools_url, "alwaysLoad": True}, **self.hub_servers}
		return [
			"--settings", msgspec.json.encode(settings).decode(),
			*(["--disallowedTools", ",".join(self.denied)] if self.denied else []),
			"--mcp-config", msgspec.json.encode({"mcpServers": servers}).decode(),
			"--allowedTools", ",".join(f"mcp__{server}" for server in servers),
		]

	def resume(self) -> None:
		""" Watches again the children a previous run was waiting for. """
		saved = msgspec.json.decode(WAITING.read_bytes(), type=dict[str, Followed | str]) if WAITING.exists() else {}
		for child_id, entry in saved.items():
			if isinstance(entry, str):
				self.follow(child_id, entry)
			else:
				config = Path(entry.config) if entry.config else None
				self.follow(child_id, entry.name, config=config, quiet=entry.quiet, wake=entry.wake, dream=entry.dream)

	def keep_rescanning(self) -> None:
		""" Rescans now, then every `RESCAN_S`, on a thread of its own. """
		threading.Thread(target=self.rescan_forever, daemon=True).start()

	def rescan_forever(self) -> None:
		while True:
			try:
				self.rescan()
			except Exception:
				LOG.exception("Reading the background sessions failed, reading them again in %d s", RESCAN_S)
			time.sleep(RESCAN_S)

	def rescan(self) -> list[str]:
		""" Follows every background session that works while nobody watches it, quietly, and gives their ids:
		one she woke with a message after its turn had ended, or that worked across a restart. """
		children = listed(accounts.Pool.load(accounts.FILE))
		with self.lock:
			found = [child_id for child_id, child in children.items() if child_id not in self.waiting and child.awake]
		for child_id in found:
			LOG.info("Following again the sister session %s (%s)", children[child_id].name, child_id)
			self.follow(child_id, children[child_id].name, config=children[child_id].config, quiet=True)
		return found

	def follow(
		self, child_id: str, name: str, *, config: Path | None = None, quiet: bool = False, wake: bool = False,
		dream: bool = False,
	) -> None:
		""" Has the child watched, once: a child she starts herself is never quiet, even when a rescan found it first. """
		with self.lock:
			watched = child_id in self.waiting
			if not quiet:
				self.quiet.discard(child_id)
			elif not watched:
				self.quiet.add(child_id)
			if wake:
				self.waking.add(child_id)
			if dream:
				self.dreams.add(child_id)
			self.waiting.setdefault(child_id, name)
			self.configs.setdefault(child_id, config)
			self.save()
		if not watched:
			first = News(child_id, name, accounts.Pool.load(accounts.FILE), config)
			for told in first.of(background.Row("working"), "running"):
				self.changed.emit(from_face(child_id, told))
			self.start_watching(child_id, name)
			if dream:
				self.dreaming.emit()

	def unfollow(self, child_id: str) -> None:
		""" Stops watching a child that is one no more under this id, as it went to another account: its end is told by no one. """
		with self.lock:
			self.unfollowed[child_id] = self.unfollowed.get(child_id, 0) + 1
			self.waiting.pop(child_id, None)
			self.configs.pop(child_id, None)
			self.save()

	def start_watching(self, child_id: str, name: str) -> None:
		threading.Thread(target=self.watch, args=(child_id, name), daemon=True).start()

	def save(self) -> None:
		""" Writes `WAITING`, the lock held. """
		saved = {
			child_id: Followed(
				name, quiet=child_id in self.quiet, wake=child_id in self.waking, config=str(self.configs.get(child_id) or ""),
				dream=child_id in self.dreams,
			)
			for child_id, name in self.waiting.items()
		}
		with stp.super_open(WAITING, "wb") as file:
			file.write(msgspec.json.encode(saved))

	def watch(self, child_id: str, name: str) -> None:
		""" Polls until the child is idle after having worked, or has been idle for `SHORT_JOB_S`, or has ended,
		telling the hub the steps its transcript gained since the last poll. """
		began = time.time()
		worked = False
		news = News(child_id, name, accounts.Pool.load(accounts.FILE), self.configs.get(child_id))
		asked: set[str] = set()
		ended, unfollowed = False, self.unfollowed.get(child_id, 0)
		while not ended:
			time.sleep(POLL_S)
			try:
				with CHANGING:
					if self.unfollowed.get(child_id, 0) != unfollowed:
						return
					# One cut by a reboot of the PC has no process: it is told failed, with its report
					row = background.row_of(child_id, self.configs.get(child_id))
				worked = worked or row.state == "working"
				ended = at_rest(row, worked=worked, began=began)
				for told in news.of(row, ("failed" if row.state == "failed" else "done") if ended else "running"):
					self.changed.emit(from_face(child_id, told))
				self.tell_asks(name, news.asked or [], asked)
			except Exception:
				LOG.exception("Watching the sister session %s (%s) failed, polling it again", name, child_id)

		self.watched(child_id, name, news.session, failed=news.state == "failed")

	def tell_asks(self, name: str, requests: list[to_hub.Asked], told: set[str]) -> None:
		""" Tells each request a child waits on once: `told` gains the ids of those it did not hold. """
		for request in requests:
			if request.request not in told:
				told.add(request.request)
				self.asks.emit(name, request)

	def watched(self, child_id: str, name: str, session: str, *, failed: bool) -> None:
		""" Stops waiting for the child, logs what it used, and tells what its end says. """
		with self.lock:
			self.waiting.pop(child_id, None)
			self.configs.pop(child_id, None)
			quiet, wake, dream = child_id in self.quiet, child_id in self.waking, child_id in self.dreams
			self.dreams.discard(child_id)
			self.quiet.discard(child_id)
			self.waking.discard(child_id)
			self.save()
		agents.log_child_usage(session, name)
		self.finished.emit(ending.read(name, child_id, session, failed=failed, quiet=quiet, wake=wake, dream=dream))


# Functions
def at_rest(row: background.Row, *, worked: bool, began: float) -> bool:
	""" Whether a child watched since `began` is idle after having worked, has been idle for `SHORT_JOB_S`, or has ended. """
	# A child asking for a permission is blocked too, but its process says it waits
	idle = row.state == "blocked" and row.status != "waiting"
	return row.state in background.ENDED or (idle and (worked or time.time() - began > SHORT_JOB_S))


def from_face(child_id: str, told: to_hub.Child) -> to_core.Child:
	""" What the hub is to be told of a child, as her face hands it to the core. """
	return to_core.Child(
		id=child_id, name=told.title, state=told.state, session=told.session, cwd=told.cwd, start=told.start, events=told.events,
		asked=told.asked,
	)


# Constants
CHILDREN: Children = Children()
""" The child sessions she waits for. """

