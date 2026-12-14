""" The child sessions she starts with `claude --bg`, which the user reads in their Code list and writes to from the hub,
and the end of their work. """
# Imports
import json
import logging
import threading
import time
from contextlib import suppress
from pathlib import Path

import msgspec
import psutil
import pyte
import stouputils as stp
from PySide6.QtCore import QObject, Signal
from winpty import PtyProcess

from clairechan.claude_code import PROBE_FLAGS, background, environment, run, stream, terminal, transcripts, trust
from clairechan.config import Config
from clairechan.face.actions.agents import service as agents
from clairechan.hub_protocol.events import outcome_of, tool_of
from clairechan.i18n import tr
from clairechan.link import to_core
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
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
	""" A child not done yet: its name, and whether it is followed quietly. """
	name: str
	quiet: bool = False


class Children(QObject):
	finished = Signal(str, str)
	""" A child's turn ended, with its name and id. """
	changed = Signal(object)
	""" What a child did since it was last told, as `News` tells it in a `to_core.Child`: the hub shows it among the conversations. """
	refused = Signal(str, str)
	""" A message did not reach a child, with the child's id and why. """

	def __init__(self) -> None:
		super().__init__()
		self.waiting: dict[str, str] = {}
		""" The children not done yet, by id, with their name. """
		self.quiet: set[str] = set()
		""" The children followed again because they work while nobody watched them, such as one she woke with a message:
		the hub shows their turn, and she is not told its end, the child answering her message itself. """
		self.lock = threading.Lock()
		self.tools_url = ""
		""" Where the tools a child may use are served, set at startup. """
		self.denied: list[str] = []
		""" The rules that deny the MCP servers and tools the tool matrix switched off, as the core last told them. """

	def start(self, name: str, brief: str, folder: str, model: str = "", effort: str = "", context: int = 0) -> str:
		""" Starts the child in `folder` and has it watched. Never `claude stop` it: that removes it from the user's list.

		Args:
			model:   As `claude --model` takes it, empty for the default one.
			effort:  As `claude --effort` takes it, empty for the default one.
			context: Tokens the child fills before it compacts, 0 for the user's `autoCompactWindow`.
		"""
		path = Path(folder).resolve()
		if any(path.is_relative_to(root) for root in Config.load().trusted_folders):
			trust.trust(path)
		options = [*(["--model", model] if model else []), *(["--effort", effort] if effort else [])]
		# The daemon that runs the child ignores this process's environment, which its settings give it
		variables = environment(folder=folder)
		settings: dict[str, object] = {
			"env": {key: variables[key] for key in ("PATH", "UV_NO_SYNC") if key in variables},
			**({"autoCompactWindow": context} if context else {}),
		}
		options += ["--settings", msgspec.json.encode(settings).decode()]
		options += ["--disallowedTools", ",".join(self.denied)] if self.denied else []
		tools = msgspec.json.encode(
			{"mcpServers": {"clairechan": {"type": "http", "url": self.tools_url, "alwaysLoad": True}}},
		).decode()
		result = run("--bg", "-n", name, *options, "--mcp-config", tools, "--allowedTools", "mcp__clairechan", "--", brief, cwd=folder)
		if not (child_id := background.started_id(result.stdout)):
			failure = f"{result.stdout} {result.stderr}"
			return tr(f"The sister session did not start: {failure}", f"La session sœur n'a pas démarré : {failure}")
		lower_priority(child_id)
		self.follow(child_id, name)
		return tr(
			f"Sister session {name} ({child_id}) started, the user reads it in the Code list. You are told when it has finished.",
			f"Session sœur {name} ({child_id}) lancée, l'utilisateur la lit dans sa liste Code. Tu seras prévenue à la fin.",
		)

	def tell(self, child_id: str, text: str) -> None:
		""" Types the user's message into the child, on a thread of its own, and has its turn watched. """
		threading.Thread(target=self.deliver, args=(child_id, text), daemon=True).start()

	def deliver(self, child_id: str, text: str) -> None:
		row = background.sessions().get(child_id)
		# Enter would answer the permission dialog of a child that waits for one
		if row and row.get("status") != "waiting" and type_into(child_id, text):
			self.follow(child_id, str(row.get("name") or child_id), quiet=True)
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
				self.follow(child_id, entry.name, quiet=entry.quiet)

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
		listed = background.sessions(PROBE_FLAGS)
		with self.lock:
			found = [child_id for child_id, row in listed.items() if child_id not in self.waiting and background.awake(row)]
		for child_id in found:
			LOG.info("Following again the sister session %s (%s)", listed[child_id].get("name"), child_id)
			self.follow(child_id, str(listed[child_id].get("name") or child_id), quiet=True)
		return found

	def follow(self, child_id: str, name: str, *, quiet: bool = False) -> None:
		""" Has the child watched, once: a child she starts herself is never quiet, even when a rescan found it first. """
		with self.lock:
			watched = child_id in self.waiting
			if not quiet:
				self.quiet.discard(child_id)
			elif not watched:
				self.quiet.add(child_id)
			self.waiting.setdefault(child_id, name)
			self.save()
		if not watched:
			if told := News(child_id, name).of("", "running"):
				self.changed.emit(told)
			self.start_watching(child_id, name)

	def start_watching(self, child_id: str, name: str) -> None:
		threading.Thread(target=self.watch, args=(child_id, name), daemon=True).start()

	def save(self) -> None:
		""" Writes `WAITING`, the lock held. """
		saved = {child_id: Followed(name, quiet=child_id in self.quiet) for child_id, name in self.waiting.items()}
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
				row = background.sessions().get(child_id, {})
				state = row.get("state", "done")
				worked = worked or state == "working"
				# A child asking for a permission is blocked too, but its process says it waits
				idle = state == "blocked" and row.get("status") != "waiting"
				ended = state in background.ENDED or (idle and (worked or time.time() - began > SHORT_JOB_S))
				if told := news.of(row.get("sessionId", ""), ("failed" if state == "failed" else "done") if ended else "running"):
					self.changed.emit(told)
			except Exception:
				LOG.exception("Watching the sister session %s (%s) failed, polling it again", name, child_id)

		self.watched(child_id, name, news.session)

	def watched(self, child_id: str, name: str, session: str) -> None:
		""" Stops waiting for the child, logs what it used, and tells her it ended unless it is quiet. """
		with self.lock:
			self.waiting.pop(child_id, None)
			quiet = child_id in self.quiet
			self.quiet.discard(child_id)
			self.save()
		agents.log_child_usage(session, name)
		if not quiet:
			self.finished.emit(name, child_id)


class News:
	""" What the hub is told of a child, each time something changed: its `state` ("running", "done" or "failed"),
	and once its session is known, its folder and the `events` its transcript gained, `start` being how many came before. """

	def __init__(self, child_id: str, name: str) -> None:
		self.child_id, self.name = child_id, name
		self.session = self.cwd = self.state = ""
		self.tail: transcripts.Tail | None = None
		self.progress = transcripts.Progress()
		self.sent = 0
		""" How many events the hub was told. """

	def of(self, session: str, state: str) -> to_core.Child | None:
		""" What changed since the last poll, None when nothing did. """
		before = (self.session, self.cwd, self.state)
		self.session, self.state = session or self.session, state
		if self.tail is None and self.session and (paths := transcripts.sessions(self.session)):
			self.tail = transcripts.Tail(paths[0], self.session)
		rows = self.tail.read() if self.tail else []
		self.cwd = self.cwd or transcripts.folder_of_session(rows)
		# Each entry's steps, then the outcomes of the tool calls it answers that failed or returned pictures
		events = [
			event for row in rows for event in [
				*self.progress.steps([row]),
				*(
					msgspec.to_builtins(outcome_of(result)) for result in stream.read(json.dumps(row))
					if isinstance(result, stream.Result)
				),
			]
		] + (self.progress.end() if state != "running" else [])
		if not events and before == (self.session, self.cwd, self.state):
			return None
		shown = [
			msgspec.to_builtins(tool_of(event["tool"], event["input"], event["use"])) if event["kind"] == "tool" else event
			for event in events
		]
		told = to_core.Child(
			id=self.child_id, name=self.name, state=state, session=self.session, cwd=self.cwd, start=self.sent, events=shown,
		)
		self.sent += len(events)
		return told


# Functions
def lower_priority(child_id: str) -> None:
	""" Puts the child's `claude` at idle priority, which the daemon that started it left at normal, and so what it runs. """
	for process in psutil.process_iter(["cmdline"]):
		cmdline: list[str] = process.info["cmdline"] or []
		if "--session-id" in cmdline and cmdline[cmdline.index("--session-id") + 1].startswith(child_id):
			process.nice(psutil.IDLE_PRIORITY_CLASS)


def type_into(child_id: str, text: str) -> bool:
	""" Types the text into the child through a terminal nobody sees, closed once sent, and says whether it could. """
	screen = pyte.Screen(200, 50)
	output = pyte.Stream(screen)
	ready = threading.Event()
	argv = [*terminal.UTF8, *background.ATTACH, child_id]
	pty = PtyProcess.spawn(argv, env=environment(), dimensions=(screen.lines, screen.columns))

	def read() -> None:
		# Read until it closes, so that the terminal never blocks on a full pipe
		with suppress(EOFError, OSError):
			while True:
				output.feed(pty.read(4096))
				if terminal.takes_input("\n".join(screen.display)):
					ready.set()

	threading.Thread(target=read, daemon=True).start()
	if shown := ready.wait(ATTACH_S):
		pty.write(terminal.PASTE.format(text))
		time.sleep(terminal.PASTE_DELAY_MS / 1000)
		pty.write("\r")
		time.sleep(SUBMIT_S)
	pty.close(force=True)
	return shown


# Constants
CHILDREN: Children = Children()
""" The child sessions she waits for. """

