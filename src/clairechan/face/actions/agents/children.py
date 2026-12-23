""" The child sessions she starts with `claude --bg`, which the user reads in their Code list and writes to from the hub,
and the end of their work. """
# Imports
import logging
import threading
import time
from contextlib import suppress
from pathlib import Path

import msgspec
import pyte
import stouputils as stp
from PySide6.QtCore import QObject, Signal
from winpty import PtyProcess

from clairechan.claude_code import PROBE_FLAGS, background, environment, run, terminal, trust
from clairechan.config import Config
from clairechan.conversations import accounts
from clairechan.face.actions.agents import ending, service as agents
from clairechan.face.actions.agents.listing import listed
from clairechan.face.actions.agents.news import News
from clairechan.face.actions.agents.restart import lower_priority
from clairechan.i18n import tr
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
ATTACH_S: float = 20.0
""" How long a child's terminal has to draw its prompt box. """
SUBMIT_S: float = 3.0
""" How long the terminal stays open after Enter, so that the child takes the message. """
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
	""" What a child did since it was last told, as `News` tells it in a `to_core.Child`: the hub shows it among the conversations. """
	refused = Signal(str, str)
	""" A message did not reach a child, with the child's id and why. """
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
		self.restarting = threading.RLock()
		""" Held while a child restarts or is typed into: no watch reads a restart, and two terminals would mix their words. """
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
		options = [*(["--model", model] if model else []), *(["--effort", effort] if effort else [])]
		# Each account's folder has its own daemon, which ignores this process's environment: its settings give the child these
		variables = environment(login.config, login.token, folder)
		settings: dict[str, object] = {
			"env": {key: variables[key] for key in ("PATH", "UV_NO_SYNC") if key in variables},
			"autoCompactWindow": context or SISTER_COMPACT_WINDOW,
		}
		options += ["--settings", msgspec.json.encode(settings).decode()]
		options += ["--disallowedTools", ",".join(self.denied)] if self.denied else []
		servers = {"clairechan": {"type": "http", "url": self.tools_url, "alwaysLoad": True}, **self.hub_servers}
		tools = msgspec.json.encode({"mcpServers": servers}).decode()
		allowed = ",".join(f"mcp__{server}" for server in servers)
		command = ("--bg", "-n", name, *options, "--mcp-config", tools, "--allowedTools", allowed, "--", brief)
		result = run(*command, cwd=folder, env=variables)
		if not (child_id := background.started_id(result.stdout)):
			failure = f"{result.stdout} {result.stderr}"
			return tr(f"The sister session did not start: {failure}", f"La session sœur n'a pas démarré : {failure}")
		lower_priority(child_id)
		self.follow(child_id, name, config=login.config, wake=wake, dream=dream)
		told = (
			tr("Its end wakes you with its report.", "Sa fin te réveillera avec son rapport.") if wake
			else tr("The user is told its end, you at your next turn.", "L'utilisateur est prévenu, toi à ton prochain tour.")
		)
		return tr(
			f"Sister session {name} ({child_id}) started, the user reads it in the Code list. {told}",
			f"Session sœur {name} ({child_id}) lancée, l'utilisateur la lit dans sa liste Code. {told}",
		)

	def tell(self, child_id: str, text: str) -> None:
		""" Types the user's message into the child, on a thread of its own, and has its turn watched. """
		threading.Thread(target=self.deliver, args=(child_id, text), daemon=True).start()

	def deliver(self, child_id: str, text: str) -> None:
		with self.restarting:
			child = listed(ended=True).get(child_id)
			# Enter would answer the permission dialog of a child that waits for one
			if child and not child.waiting and type_into(child_id, text, child.config):
				# Attaching starts again a child that has no process, at normal priority
				lower_priority(child_id)
				self.follow(child_id, child.name, config=child.config, quiet=True)
				return
		self.refused.emit(child_id, tr(
			"Your message did not reach the sister session: it waits for a permission, or its terminal did not open.",
			"Ton message n'a pas atteint la session sœur : elle attend une permission, ou son terminal ne s'est pas ouvert.",
		))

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
		""" Follows every background session `claude agents` lists that works while nobody watches it, quietly,
		and gives their ids: one she woke with a message after its turn had ended, or that worked across a restart. """
		children = listed(PROBE_FLAGS)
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
			if told := News(child_id, name).of("", "running"):
				self.changed.emit(told)
			self.start_watching(child_id, name)
			if dream:
				self.dreaming.emit()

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
		news = News(child_id, name)
		ended = False
		while not ended:
			time.sleep(POLL_S)
			try:
				with self.restarting:
					# One cut by a reboot of the PC has no process: it is told failed, with its report
					row = background.sessions(config=self.configs.get(child_id), ended=True).get(child_id, {})
				state = row.get("state", "done")
				worked = worked or state == "working"
				# A child asking for a permission is blocked too, but its process says it waits
				idle = state == "blocked" and row.get("status") != "waiting"
				ended = state in background.ENDED or (idle and (worked or time.time() - began > SHORT_JOB_S))
				if told := news.of(row.get("sessionId", ""), ("failed" if state == "failed" else "done") if ended else "running"):
					self.changed.emit(told)
			except Exception:
				LOG.exception("Watching the sister session %s (%s) failed, polling it again", name, child_id)

		self.watched(child_id, name, news.session, failed=news.state == "failed")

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
def type_into(child_id: str, text: str, config: Path | None) -> bool:
	""" Types the text into the child through a terminal nobody sees, closed once sent, and says whether it could. """
	screen = pyte.Screen(200, 50)
	output = pyte.Stream(screen)
	ready = threading.Event()
	argv = [*terminal.UTF8, *background.ATTACH, child_id]
	pty = PtyProcess.spawn(argv, env=environment(config), dimensions=(screen.lines, screen.columns))

	def read() -> None:
		# Read until it closes, so that the terminal never blocks on a full pipe
		with suppress(EOFError, OSError):
			while True:
				output.feed(pty.read(4096))
				if terminal.takes_input(terminal.screen_text(screen)):
					ready.set()

	threading.Thread(target=read, daemon=True).start()
	if shown := ready.wait(ATTACH_S):
		pty.write(terminal.PASTE.format(text))
		time.sleep(terminal.PASTE_DELAY_MS / 1000)
		pty.write("\r")
		time.sleep(SUBMIT_S)
	# The attach may end on its own while winpty kills it, which Windows then refuses
	with suppress(PermissionError):
		pty.close(force=True)
	return shown


# Constants
CHILDREN: Children = Children()
""" The child sessions she waits for. """

