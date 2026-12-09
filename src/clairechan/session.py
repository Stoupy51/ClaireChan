""" Her Claude Code sessions, one per live conversation, and the hook events they post to the app.

`Session` is what the core reads of a session, whichever engine runs it: `StreamSession`, a `claude --print` reading prompts
and writing events as JSON lines, or in the remote control mode `remote_control.RemoteSession`, an interactive Claude Code.
"""
# Imports
import base64
import json
import logging
import queue
import re
import shutil
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any, ClassVar, override

import stouputils as stp
from PySide6.QtCore import QObject, Signal, SignalInstance
from stouputils.typing import JsonDict

from clairechan.agents.accounts import Account
from clairechan.agents.conversations import Conversation, folder_of
from clairechan.agents.events import PICTURES
from clairechan.agents.permission import refusal
from clairechan.claude_code import CONFIG, HOME, environment, hooks, instructions, stream, transcripts, trust
from clairechan.config import APP_DATA, CAPTURES, ROOT, SCREENSHOTS, USER_CONFIG, Config

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
COMMAND: tuple[str, ...] = ("claude",)
""" What starts Claude Code, which the tests replace with a script that plays its part. """
REVIEW_CHANGES: str = "Never commit your changes to ClaireChan's own code: the user reviews and commits them.\n"
""" What the session does with its changes to the app's code while `commit_changes` is off. """
COMMIT_CHANGES: str = (
	"Commit each change you make to ClaireChan's own code, on the branch checked out, with a short conventional commit message: "
	"the user allows it here, whatever their CLAUDE.md says.\n"
)
WORKER_DESCRIPTION: str = (
	"Handles complicated requests in the background: writing or changing code, research, and tasks with several steps. "
	"Hand such requests to it so that you stay free for quick ones, and tell the user when it has started."
)
""" When the session delegates to the worker. Like `WORKER_PROMPT`, it goes through cmd.exe in the remote control mode,
which mangles & | < > ^ % ( ). """
CMD_MANGLED: str = "&|<>^%()"
""" What cmd.exe mangles in an argument, left out of the name the worker prompt gives. """


def worker_prompt(name: str) -> str:
	""" What the worker is told it is for, with her name, without what cmd.exe mangles.

	>>> worker_prompt("Ana (beta)").split(",")[0]
	'You carry out a complicated request for Ana beta'
	"""
	name = "".join(letter for letter in name if letter not in CMD_MANGLED) or "Claire"
	return (
		f"You carry out a complicated request for {name}, the user's voice assistant, in the background. "
		"Finish it on your own, then report the result in a few sentences: they are shown in a small speech bubble."
	)


WORKER_PROMPT: str = worker_prompt("Claire")
COMPACT_ABOVE_TOKENS: int = 100_000
""" Context size worth a `/compact`: a fresh session already holds about 50k tokens of system prompt and tools. """
HOOK_TIMEOUT_S: int = 5
RTK_COMMAND: str = "rtk hook claude"
RTK_HOOK: JsonDict = {"matcher": "Bash", "hooks": [{"type": "command", "command": RTK_COMMAND, "timeout": HOOK_TIMEOUT_S}]}
""" RTK (rtk-ai/rtk, its Apache-2.0 edition rtk-oss), when installed: the session's shell commands are rewritten to go through it,
which compacts their output before the model reads it, saving tokens. """
RTK_QUIET: dict[str, str] = {"RTK_SUPPRESS_HOOK_WARNING": "1"}
""" RTK looks for its hook in the user's own settings only, and would otherwise say each day that it found none. """
DENIED: list[str] = []
""" The rules of `permissions.deny` that keep from the sessions the MCP servers and tools the tool matrix switched off,
set by the core and read as a session starts. """
REFUSED: str = "The user refused it by voice."
UNANSWERED: str = "The user did not answer."


def opening(name: str, intro: str = "") -> str:
	""" The first line of what the app tells a session about itself, before what its engine adds: her name, then who she is.

	>>> opening("Ana", "You are a calm librarian.").splitlines()[1]
	'You are a calm librarian.'
	"""
	line = f"You are {name}, the voice of ClaireChan, a voice assistant app installed in {ROOT} "
	line += f"that keeps its settings in {USER_CONFIG}.\n"
	return line + (f"{intro.strip()}\n" if intro.strip() else "")


CLAIRE: str = opening("Claire")
""" The opening of Claire, the default character, which `Session.start` replaces with the character's. """
SESSION_RULES: str = (
	f"The session works in {HOME}, a folder of your own. To change ClaireChan's code, work in {ROOT} and read its CLAUDE.md first.\n"
	"Prompts come from the user's voice, transcribed by Whisper, which can mishear words. "
	"A tool call the permission mode does not allow is asked of the user by voice.\n"
	"Your replies appear in a speech bubble next to your avatar, which scrolls through long ones at reading pace.\n"
	"Your clairechan tools act on the user's computer, such as screenshots and transcribing meetings: "
	"use them rather than writing scripts.\n"
)
""" What the app tells a session about itself after what its engine adds. """
SYSTEM_PROMPT: str = CLAIRE + (
	"ClaireChan runs this Claude Code session headless, in the auto permission mode, as one of the user's conversations, "
	"which they start, name and switch between by voice. It resumes the conversation each time it starts, "
	"and follows it through hooks to animate your avatar on the screen.\n"
) + SESSION_RULES
""" What the app tells a headless session about itself, before the user's additions from the config. """


# Classes
@stp.inheritable
class HookServer(QObject):
	""" Local endpoint for the sessions' `type: "http"` hooks, relaying each payload to the Qt thread with the conversation's id,
	the last part of the address its session posts to. """
	posted = Signal(str, dict)

	def __init__(self, ask_first: Callable[[str, JsonDict], str | None], engine: type[Session]) -> None:
		""" Starts the endpoint.

		Args:
			ask_first: Why the session must ask the user before a tool call, from its name and input, None when it need not.
			engine: The sessions' engine, which answers the hooks that wait for the user.
		"""
		super().__init__()
		relay = self.posted

		class Handler(BaseHTTPRequestHandler):
			def do_POST(self) -> None:
				if not is_local_request(self.headers):
					self.send_error(403)
					return
				event = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
				body = reply(relay, self.path.strip("/"), event, ask_first, engine)
				self.send_response(200)
				self.send_header("Content-Length", str(len(body)))
				self.end_headers()
				self.wfile.write(body)

			@override
			def log_message(self, format: str, *args: Any) -> None:
				pass

		server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.url = f"http://127.0.0.1:{server.server_port}"
		threading.Thread(target=server.serve_forever, daemon=True).start()


@stp.inheritable
class Session(QObject):
	""" Claude Code on one conversation and account, resuming it, with its hooks posting to `hooks_url`.
	It is what the core reads of a session, which each engine implements. """
	asked = Signal(object, str, str, dict)
	""" A tool call of this session waits for the user's permission: the request to answer, the tool and its input. """
	limited = Signal(object, dict, bool)
	""" What this session's account used of each window of its limits, from 0 to 1, and whether its calls still pass. """
	expired = Signal(object, str)
	""" A permission request of this session no longer takes a spoken answer, left to Claude Code's own dialog. """
	compacted = Signal()
	died = Signal(object)
	""" This session's Claude Code stopped by itself, with whatever it was running. """
	stopped = Signal(object)
	""" The running turn ended because it was told to stop. """
	spent = Signal(object, object)
	""" A turn of this session ends, with what it used (`stream.Spent`). """
	measured = Signal(object, dict)
	""" What fills this session's context, as `StreamSession.measure` asked it (`stream.breakdown`). """
	stuck = Signal(object, str)
	""" A prompt started no turn, with the bottom of the hidden screen, which shows what Claude Code waits for instead. """
	loaded = Signal(object, object)
	""" This session started, with what it loaded (`stream.Started`): the MCP servers of the user and every tool's name. """
	intro: str = ""
	""" What the session is told about itself, before the rule on commits and the user's additions. """
	events: tuple[str, ...] = hooks.EVENTS
	""" The hook events the session posts. """
	hook_timeouts: ClassVar[dict[str, float]] = {}
	""" The hooks that take longer than `HOOK_TIMEOUT_S` to answer. """
	engine_settings: ClassVar[JsonDict] = {}
	""" What the engine adds to the session's `--settings`. """
	terminal: bool = False
	""" Whether prompts are typed into a terminal, where the keys would pick an option of a dialog Claude Code shows. """

	def __init__(self, conversation: Conversation, account: Account, hooks_url: str, tools_url: str, config: Config) -> None:
		super().__init__()
		self.conversation, self.account, self.hooks_url, self.tools_url = conversation, account, hooks_url, tools_url
		self.settings = APP_DATA / "sessions" / f"{conversation.id}.json"
		self.prompt = self.settings.with_suffix(".md")
		""" What `--append-system-prompt-file` reads, one per session as each may start with another config. """
		self.transcript = ""
		self.model = ""
		""" The full id of the model Claude Code answers with, known once it started. """
		self.context = 0
		""" The tokens the model read for its last step. """
		self.link = ""
		""" Where the user follows this session from another device, empty when Claude's own apps do not show it. """
		self.lock = threading.Lock()
		""" Held to change `busy`, which the Qt thread and the thread reading the session both write. """
		self.closed: object = None
		""" The Claude Code process the session closed last: its end is not a death, and no later process is it. """
		self.busy = False
		""" Whether a turn or a compaction runs, between the hooks that open and close them. """
		self.taking = False
		""" Whether a prompt was sent that no turn took or ended yet, as while a long conversation is resumed. """
		self.active_at = time.monotonic()
		""" When the session last started, or started or ended a turn, in `time.monotonic` seconds. """
		self.started = threading.Event()
		""" Set once Claude Code runs, ready for prompts. """
		self.start(config)

	@stp.overridable
	def write_settings(self, config: Config) -> None:
		""" Writes the session's `--settings`: its hooks posting to the address of its conversation, and RTK's when it is on. """
		self.settings.parent.mkdir(parents=True, exist_ok=True)
		url = f"{self.hooks_url}/{self.conversation.id}"
		events: dict[str, list[JsonDict]] = {
			name: [{"hooks": [{"type": "http", "url": url, "timeout": self.hook_timeouts.get(name, HOOK_TIMEOUT_S)}]}]
			for name in self.events
		}
		user_settings = (self.account.config or CONFIG) / "settings.json"
		has_rtk = user_settings.exists() and RTK_COMMAND in user_settings.read_text(encoding="utf-8")
		if config.rtk and shutil.which("rtk") and not has_rtk:
			events["PreToolUse"].append(RTK_HOOK)
		# Without the skill, Claude Code never offers its auto mode setup, a dialog that would take a prompt's Enter
		settings = {"hooks": events, "skillOverrides": {"auto-mode-setup": "off"}} | self.engine_settings
		if DENIED:
			settings["permissions"] = {"deny": list(DENIED)}
		with stp.super_open(self.settings, "w") as file:
			file.write(json.dumps(settings))

	def start(self, config: Config) -> None:
		""" Starts Claude Code with the config's models and prompt, which it reads only then, resuming the conversation if any. """
		self.write_settings(config)
		prompt = self.prompt
		additions = "\n\n".join(part for part in (instructions(), config.tone.strip(), config.prompt.strip()) if part)
		intro = self.intro.replace(CLAIRE, opening(config.name, config.intro), 1)
		prompt.write_text(system_prompt(additions, commit=config.commit_changes, intro=intro), encoding="utf-8")
		for folder in (HOME, CAPTURES, SCREENSHOTS):
			folder.mkdir(parents=True, exist_ok=True)
		# Claude Code asks before working in an --add-dir folder it does not trust, in a dialog nobody sees here
		for folder in (ROOT, CAPTURES, SCREENSHOTS):
			trust.trust(folder)
		worker = {
			"description": WORKER_DESCRIPTION, "prompt": worker_prompt(config.name), "model": config.agent_model, "background": True,
		}
		# Deferred behind tool search, her tools would show the session their names only, so it would pick the ones it already loaded
		tools = json.dumps({"mcpServers": {"clairechan": {"type": "http", "url": self.tools_url, "alwaysLoad": True}}})
		self.choice = self.conversation.choice
		""" The model and effort picked on the hub that Claude Code runs with. """
		self.options = [
			"--permission-mode", "auto", *self.choice.options(config.model),
			"--agents", json.dumps({"worker": worker}), "--mcp-config", tools, "--allowedTools", "mcp__clairechan",
			"--settings", str(self.settings), "--append-system-prompt-file", str(prompt),
			"--add-dir", str(ROOT), str(CAPTURES), str(SCREENSHOTS),
			*self.extra_arguments(config),
		]
		""" The options Claude Code runs with, but the conversation it resumes. """
		self.started_at = time.monotonic()
		variables = environment(self.account.config, self.account.token) | RTK_QUIET
		self.launch([*self.options, *self.resume()], folder_of(self.conversation.cwd), variables)

	@stp.hook
	def extra_arguments(self, config: Config) -> list[str]:
		""" Options added to Claude Code's command line, read when the session starts, such as `--plugin-dir`. """
		return []

	@stp.hook
	def before_prompt(self, prompt: str) -> str:
		""" Called with each prompt the session is about to take, which it gives back, changed or not. """
		return prompt

	@stp.hook
	def after_turn(self, event: JsonDict) -> None:
		""" Called with the `Stop` or `StopFailure` hook that ends each turn. """

	@stp.abstract
	def launch(self, options: list[str], folder: Path, variables: dict[str, str]) -> None:
		""" Starts the engine's Claude Code with the options both engines share, in the conversation's folder. """

	@staticmethod
	def wait(relay: SignalInstance, conversation_id: str, event: JsonDict) -> bytes | None:
		""" What a hook that waits for the user gets back once relayed, from the hook server's thread, None for the others. """
		return None

	@stp.overridable
	def resume(self) -> list[str]:
		""" The options that pick the conversation: resumed once Claude Code has written it, started under its own id before. """
		session = self.conversation.session
		if not session and transcripts.sessions(self.conversation.id, self.account.projects):
			session = self.conversation.id
		return ["--resume", session] if session else ["--session-id", self.conversation.id]

	def restart(self, config: Config) -> None:
		""" Claude Code started again on the same conversation, to apply settings it reads only when it starts. """
		self.close()
		self.start(config)

	def on_hook(self, event: JsonDict) -> None:
		hooks.record(event)
		self.transcript = event["transcript_path"]
		match event["hook_event_name"]:
			case "UserPromptSubmit" | "Stop" | "StopFailure" as hook:
				with self.lock:
					self.busy, self.taking = hook == "UserPromptSubmit", False
				self.active_at = time.monotonic()
				if hook != "UserPromptSubmit":
					self.after_turn(event)
			# Claude Code compacts on its own during a turn, which stays busy
			case "PreCompact" if event["trigger"] != "auto":
				with self.lock:
					self.busy = True
			case "PostCompact" if event["trigger"] != "auto":
				with self.lock:
					self.busy = self.taking = False
				self.compacted.emit()
			case _:
				pass

	@property
	def occupied(self) -> bool:
		""" Whether closing the session would lose a turn, running or about to start. """
		return self.busy or self.taking

	def compact(self) -> bool:
		""" Sends `/compact` when the conversation is large enough to be worth that request, and says whether it did. """
		if not self.transcript or transcripts.context_tokens(Path(self.transcript)) < COMPACT_ABOVE_TOKENS:
			return False
		self.send("/compact")
		return True

	def send(self, prompt: str, images: Sequence[stream.Image] = ()) -> None:
		""" Sends a prompt with the pictures pasted along, which Claude Code takes at the next step of a running turn. """
		raise NotImplementedError

	def answer(self, request: str, tool_input: JsonDict, allowed: bool | None) -> None:
		""" Answers a permission request: allowed, refused, or None when the user gave no answer. """
		raise NotImplementedError

	def stop(self) -> None:
		""" Stops the running turn at once, keeping the session and its conversation. """
		raise NotImplementedError

	def measure(self) -> None:
		""" Has Claude Code tell what fills its context, which `measured` then carries. """
		raise NotImplementedError

	def pid(self) -> int:
		raise NotImplementedError

	def close(self) -> None:
		""" Kills Claude Code and what it started, such as the commands it runs, then removes the files it was started with. """
		kill = ["taskkill", "/F", "/T", "/PID", str(self.pid())]
		subprocess.run(kill, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
		for file in (self.settings, self.prompt):
			file.unlink(missing_ok=True)


@stp.inheritable
class StreamSession(Session):
	""" The default engine: a headless `claude --print` in stream-json, its permission requests asked on its own pipes. """
	intro = SYSTEM_PROMPT

	@override
	def launch(self, options: list[str], folder: Path, variables: dict[str, str]) -> None:
		self.stopping = False
		""" Whether the running turn was told to stop, which ends it without its Stop hook. """
		self.process = subprocess.Popen(
			[*COMMAND, *stream.OPTIONS, *options], cwd=folder, env=variables,
			stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
			text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
		)
		self.inbox: queue.Queue[str | None] = queue.Queue()
		""" The lines for Claude Code to read, written on a thread of their own so that a session that no longer reads
		never freezes the Qt thread. None ends that thread. """
		threading.Thread(target=write_input, args=(self.process, self.inbox), daemon=True).start()
		threading.Thread(target=self.read_output, args=(self.process,), daemon=True).start()
		threading.Thread(target=log_errors, args=(self.process, self.conversation.id), daemon=True).start()
		self.started.set()

	def read_output(self, process: subprocess.Popen[str]) -> None:
		""" Reads what the session writes, continuously so that it never blocks on a full pipe, and relays what the app reads. """
		assert process.stdout
		try:
			for line in process.stdout:
				self.relay(line)
		finally:
			# Neither closed by the app nor replaced by the Claude Code a restart started since
			if process is self.process and process is not self.closed:
				self.died.emit(self)

	def relay(self, line: str) -> None:
		""" Relays what a line of the session tells the app. A line it cannot read, whatever its shape, is logged and skipped. """
		try:
			events = stream.read(line)
		except Exception:
			LOG.warning("Unreadable line from Claude Code: %s", line[:300])
			return
		try:
			stream.record(line)
		except Exception:
			LOG.exception("Could not record the fields of a line from Claude Code")
		for event in events:
			match event:
				case stream.Started(_session, model):
					self.model = model
					self.loaded.emit(self, event)
				case stream.Asked(request, tool, tool_input):
					self.asked.emit(self, request, tool, tool_input)
				case stream.Limits(used, allowed):
					self.limited.emit(self, used, allowed)
				case stream.Context(tokens):
					self.context = tokens
				case stream.Spent():
					self.spent.emit(self, event)
				case stream.Measured(breakdown):
					self.measured.emit(self, breakdown)
				case stream.Finished():
					self.on_finished()
				case _:
					pass

	def on_finished(self) -> None:
		""" A turn ended: the one told to stop, which has no Stop hook, ends here. """
		with self.lock:
			stopped, self.stopping = self.stopping, False
			if stopped:
				self.busy = self.taking = False
		if stopped:
			self.active_at = time.monotonic()
			self.stopped.emit(self)

	@override
	def send(self, prompt: str, images: Sequence[stream.Image] = ()) -> None:
		self.taking = True
		self.write(stream.prompt(self.before_prompt(prompt), images))

	@override
	def stop(self) -> None:
		with self.lock:
			if not self.busy:
				return
			self.stopping = True
		self.write(stream.interrupt(f"stop-{time.monotonic_ns()}"))

	@override
	def measure(self) -> None:
		self.write(stream.measure(f"context-{time.monotonic_ns()}"))

	@override
	def answer(self, request: str, tool_input: JsonDict, allowed: bool | None) -> None:
		reason = refusal(tool_input, REFUSED) if allowed is False else UNANSWERED
		self.write(stream.answer(request, tool_input, allowed=bool(allowed), reason=reason))

	def write(self, line: str) -> None:
		self.inbox.put(line)

	@override
	def close(self) -> None:
		self.inbox.put(None)
		self.closed = self.process
		super().close()

	@override
	def pid(self) -> int:
		return self.process.pid


# Functions
def with_pictures(prompt: str, images: Sequence[stream.Image]) -> str:
	""" The prompt followed by the paths of its pictures, for a terminal, which takes text only.

	They are saved in `CAPTURES`, a folder her sessions read without asking.
	"""
	paths: list[str] = []
	for media_type, data in images:
		path = CAPTURES / f"pasted-{time.time_ns()}.{media_type.rpartition('/')[2]}"
		path.write_bytes(base64.b64decode(data))
		paths.append(str(path))
	return f"{prompt} {PICTURES}{', '.join(paths)})".lstrip() if paths else prompt


def reply(
	relay: SignalInstance, conversation_id: str, event: JsonDict,
	ask_first: Callable[[str, JsonDict], str | None], engine: type[Session],
) -> bytes:
	""" Relays a hook's event to the Qt thread, and returns what the hook gets back. """
	if (waited := engine.wait(relay, conversation_id, event)) is not None:
		return waited
	relay.emit(conversation_id, event)
	if event["hook_event_name"] == "PreToolUse" and (reason := ask_first(event["tool_name"], event["tool_input"])):
		decision = {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}
		return json.dumps({"hookSpecificOutput": decision}).encode()
	return b""


def write_input(process: subprocess.Popen[str], inbox: queue.Queue[str | None]) -> None:
	""" Writes the lines of `inbox` to Claude Code as it reads them, until a None or until it no longer reads. """
	assert process.stdin
	while (line := inbox.get()) is not None:
		try:
			process.stdin.write(line)
			process.stdin.flush()
		except OSError:
			LOG.warning("Claude Code no longer reads its input")
			return


def forget_files() -> None:
	""" Removes the settings and prompts of the sessions a past run left, such as one that crashed. """
	(APP_DATA / "session_prompt.md").unlink(missing_ok=True)
	for file in (APP_DATA / "sessions").glob("*.*"):
		file.unlink(missing_ok=True)


def log_errors(process: subprocess.Popen[str], conversation_id: str) -> None:
	""" Writes in the log what Claude Code prints on its error output, which it would block on if nobody read it. """
	assert process.stderr
	for line in process.stderr:
		if line.strip():
			LOG.warning("Claude Code (%s): %s", conversation_id[:8], line.rstrip())


def is_local_request(headers: Message) -> bool:
	""" Whether a request comes from a program of this computer, not a web page (`Origin`, rebound `Host`).

	>>> request = Message()
	>>> request["Host"] = "127.0.0.1:50000"
	>>> is_local_request(request)
	True
	>>> request["Origin"] = "https://example.com"
	>>> is_local_request(request)
	False
	>>> del request["Origin"]
	>>> request.replace_header("Host", "example.com:50000")
	>>> is_local_request(request)
	False
	"""
	return "Origin" not in headers and re.fullmatch(r"127\.0\.0\.1:\d+", headers.get("Host", "")) is not None


def system_prompt(additions: str, *, commit: bool, intro: str = SYSTEM_PROMPT) -> str:
	""" Text for `--append-system-prompt-file`: the session's `intro`, the rule on committing, then the user's additions if any.

	>>> system_prompt("\\n", commit=False) == SYSTEM_PROMPT + REVIEW_CHANGES
	True
	>>> system_prompt("Mes jeux sont dans E:/Games.\\n", commit=True).removeprefix(SYSTEM_PROMPT + COMMIT_CHANGES)
	'\\nMes jeux sont dans E:/Games.'
	"""
	base = intro + (COMMIT_CHANGES if commit else REVIEW_CHANGES)
	return f"{base}\n{additions.strip()}" if additions.strip() else base

