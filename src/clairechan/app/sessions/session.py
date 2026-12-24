""" Claude Code on one conversation, as the core reads it, whichever engine runs it.
`Session` is what the core reads of a session: `stream.StreamSession`, a `claude --print` reading prompts and writing events as
JSON lines, or in the remote control mode `remote.RemoteSession`, an interactive Claude Code. Its hooks post to
`hook_server.HookServer`, and `prompt` gives what it is told. """
# Imports
import json
import math
import shutil
import threading
import time
from collections.abc import Sequence
from concurrent.futures import Future
from dataclasses import replace
from pathlib import Path
from typing import ClassVar

import stouputils as stp
from PySide6.QtCore import QObject, Signal, SignalInstance
from stouputils.typing import JsonDict

from clairechan.app.sessions.prompt import CLAIRE, HAND_OFF, opening, system_prompt
from clairechan.claude_code import (
	CONFIG,
	HOME,
	Choice,
	environment,
	hooks,
	instructions,
	is_claude,
	resume,
	stream,
	transcripts,
	trust,
)
from clairechan.claude_code.usage import stop_hooks_ended
from clairechan.config import SCREENSHOTS, Config
from clairechan.conversations.accounts import Account
from clairechan.conversations.registry import Conversation, folder_of
from clairechan.paths import APP_DATA, CAPTURES, ROOT

# Constants
COMMAND: tuple[str, ...] = ("claude",)
""" What starts Claude Code, which the tests replace with a script that plays its part. """
COMPACT_ABOVE_TOKENS: int = 100_000
""" Context size worth a `/compact`: a fresh session already holds about 50k tokens of system prompt and tools. """
HOOK_TIMEOUT_S: int = 5
STOP_HOOKS_S: float = 60.0
""" The longest the Stop hooks of a turn are waited for, as a transcript may never tell their end. """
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


# Classes
@stp.inheritable
class Session(QObject):
	""" Claude Code on one conversation and account, resuming it, with its hooks posting to `hooks_url`.
	It is what the core reads of a session, which each engine implements. """
	happened = Signal(object, object)
	""" What happened in this session, as its engine tells it (`Told`): its start, a permission request and its expiry,
	the death of its Claude Code, and the events of its turns the hub keeps. """
	compacted = Signal()
	stopped = Signal(object)
	""" The running turn ended because it was told to stop. """
	stuck = Signal(object, str)
	""" A prompt started no turn, with the bottom of the hidden screen, which shows what Claude Code waits for instead. """
	intro: str = ""
	""" What the session is told about itself, before the rule on commits and the user's additions. """
	events: tuple[str, ...] = hooks.EVENTS
	""" The hook events the session posts. """
	engine_settings: ClassVar[JsonDict] = {}
	""" What the engine adds to the session's `--settings`. """
	terminal: bool = False
	""" Whether prompts are typed into a terminal, where the keys would pick an option of a dialog Claude Code shows. """
	hub_listens: bool = False
	""" Whether the hub follows the conversation, which the core sets: what only the hub needs is not read when it does not. """

	def __init__(
		self, conversation: Conversation, account: Account, hooks_url: str, tools_url: str, config: Config,
		hub_servers: dict[str, dict[str, str]] | None = None, *, hand_off: bool = False,
	) -> None:
		super().__init__()
		self.conversation, self.account, self.hooks_url, self.tools_url = conversation, account, hooks_url, tools_url
		self.hand_off = hand_off
		self.hub_servers = hub_servers or {}
		""" The MCP servers of the hub's tools, the mind maps, while the PC is the hub's runner. """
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
		self.closed: object = None
		""" The Claude Code process the session closed last: its end is not a death, and no later process is it. """
		self.busy = False
		""" Whether a turn or a compaction runs, between the hooks that open and close them. """
		self.taking = False
		""" Whether a prompt was sent that no turn took or ended yet, as while a long conversation is resumed. """
		self.active_at = time.monotonic()
		""" When the session last started, or started or ended a turn, in `time.monotonic` seconds. """
		self.stopped_at = -math.inf
		""" When the last turn that ran its Stop hooks ended, in `time.monotonic` seconds. """
		self.started = threading.Event()
		""" Set once Claude Code runs, ready for prompts. """
		self.start(config)

	def hook_timeouts(self) -> dict[str, float]:
		""" The hooks that take longer than `HOOK_TIMEOUT_S` to answer, with the seconds Claude Code waits for each. """
		return {}

	@stp.overridable
	def write_settings(self, config: Config) -> None:
		""" Writes the session's `--settings`: its hooks posting to the address of its conversation, and RTK's when it is on. """
		self.settings.parent.mkdir(parents=True, exist_ok=True)
		url = f"{self.hooks_url}/{self.conversation.id}"
		timeouts = self.hook_timeouts()
		events: dict[str, list[JsonDict]] = {
			name: [{"hooks": [{"type": "http", "url": url, "timeout": timeouts.get(name, HOOK_TIMEOUT_S)}]}]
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
		self.permission_wait_s = config.permission_wait_s
		self.settings.parent.mkdir(parents=True, exist_ok=True)

		prompt = self.prompt
		additions = "\n\n".join(part for part in (instructions(), config.tone.strip(), config.prompt.strip()) if part)
		intro = self.intro.replace(CLAIRE, opening(config.name, config.intro), 1)
		if self.hand_off:
			intro += HAND_OFF
		if not is_claude(config.agent_model):
			intro += f"\nDefault sister session: child_session with engine=codex and model={config.agent_model}.\n"
		prompt.write_text(system_prompt(additions, commit=config.commit_changes, intro=intro), encoding="utf-8")

		for folder in (HOME, CAPTURES, SCREENSHOTS):
			folder.mkdir(parents=True, exist_ok=True)

		self.choice = self.conversation.choice
		if self.account.engine == "codex":
			self.started_at = time.monotonic()
			self.launch([], folder_of(self.conversation.cwd), {})
			return

		self.write_settings(config)
		# Claude Code asks before working in an --add-dir folder it does not trust, in a dialog nobody sees here
		trust.prepare(self.account.config, ROOT, CAPTURES, SCREENSHOTS)
		# Deferred behind tool search, her tools would show the session their names only, so it would pick the ones it already loaded
		servers = {"clairechan": {"type": "http", "url": self.tools_url, "alwaysLoad": True}, **self.hub_servers}
		chosen = replace(self.choice, effort=self.choice.effort or Choice.offered("", config.effort).effort)
		picked = chosen.options(config.model if is_claude(config.model) else "sonnet")
		if picked[1] == "opus" and not chosen.effort and self.account.effort:
			picked.extend(["--effort", self.account.effort])
		self.options = [
			"--permission-mode", "auto", *picked,
			"--mcp-config", json.dumps({"mcpServers": servers}), "--allowedTools", ",".join(f"mcp__{name}" for name in servers),
			"--settings", str(self.settings), "--append-system-prompt-file", str(prompt),
			"--add-dir", str(ROOT), str(CAPTURES), str(SCREENSHOTS),
			*self.extra_arguments(config),
		]
		""" The options Claude Code runs with, but the conversation it resumes. """
		self.started_at = time.monotonic()
		folder = folder_of(self.conversation.cwd)
		variables = environment(self.account.config, self.account.token, folder) | RTK_QUIET
		self.launch([*self.options, *self.resume()], folder, variables)

	@stp.hook
	def extra_arguments(self, config: Config) -> list[str]:
		""" Options added to Claude Code's command line, read when the session starts, such as `--plugin-dir`. """
		return []

	@stp.hook
	def before_prompt(self, prompt: str) -> str:
		""" Called with each prompt the session is about to take, which it gives back, changed or not. """
		return prompt

	@stp.hook
	def after_turn(self, event: hooks.TurnEnd) -> None:
		""" Called with the `Stop` or `StopFailure` hook that ends each turn. """

	@stp.abstract
	def launch(self, options: list[str], folder: Path, variables: dict[str, str]) -> None:
		""" Starts the engine's Claude Code with the options both engines share, in the conversation's folder. """

	@staticmethod
	def wait(relay: SignalInstance, conversation_id: str, event: hooks.Event) -> bytes | None:
		""" What a hook that waits for the user gets back once relayed, from the hook server's thread, None for the others. """
		return None

	@stp.overridable
	def resume(self) -> list[str]:
		""" The options that pick the conversation: resumed once Claude Code has written it, started under its own id before. """
		return resume.pick(self.conversation.session, self.conversation.id, self.account.projects)

	def restart(self, config: Config) -> None:
		""" Claude Code started again on the same conversation, to apply settings it reads only when it starts. """
		self.close()
		self.start(config)

	def on_hook(self, event: hooks.Event) -> None:
		self.transcript = event.transcript_path
		match event:
			case hooks.UserPromptSubmit():
				self.busy, self.taking = True, False
				self.active_at = time.monotonic()
			case hooks.TurnEnd():
				self.busy = self.taking = False
				self.active_at = time.monotonic()
				# Codex tells its turns as these events too, with no transcript
				if isinstance(event, hooks.Stop) and event.transcript_path:
					self.stopped_at = self.active_at
				self.after_turn(event)
			# Claude Code compacts on its own during a turn, which stays busy
			case hooks.PreCompact(trigger=trigger) if trigger != "auto":
				self.busy = True
			case hooks.PostCompact(trigger=trigger) if trigger != "auto":
				self.busy = self.taking = False
				self.compacted.emit()
			case _:
				# The session follows only the turns and the compactions
				pass

	@property
	def occupied(self) -> bool:
		""" Whether closing the session would lose a turn, running or about to start. """
		return self.busy or self.taking

	def stop_hooks_running(self) -> bool:
		""" Whether the Stop hooks of a turn that ended still run, which closing the session would cut. """
		if time.monotonic() - self.stopped_at > STOP_HOOKS_S:
			return False
		return not stop_hooks_ended(transcripts.last_turn(Path(self.transcript)))

	def compact(self) -> bool:
		""" Sends `/compact` when the conversation is large enough to be worth that request, and says whether it did. """
		if not self.transcript or transcripts.context_tokens(Path(self.transcript)) < COMPACT_ABOVE_TOKENS:
			return False
		self.send("/compact")
		return True

	def send(self, prompt: str, images: Sequence[stream.Image] = ()) -> None:
		""" Sends a prompt with the pictures pasted along, which Claude Code takes at the next step of a running turn. """
		raise NotImplementedError

	def answer(self, request: str, tool_input: JsonDict, *, allowed: bool | None, answers: dict[str, str] | None = None) -> None:
		""" Answers a permission request: allowed, refused, or None when the user gave no answer, which refuses it in the headless
		mode and leaves it to Claude Code's own dialog in the remote control mode. `answers` are those picked for a question. """
		raise NotImplementedError

	def stop(self) -> None:
		""" Stops the running turn at once, keeping the session and its conversation. """
		raise NotImplementedError

	def background(self) -> None:
		""" Has the commands the running turn waits for go on in the background, so that the turn goes on. """
		raise NotImplementedError

	def measure(self) -> None:
		""" Has Claude Code tell what fills its context, which `happened` then carries. """
		raise NotImplementedError

	def pid(self) -> int:
		raise NotImplementedError

	def close(self) -> Future[None] | None:
		""" Kills Claude Code and what it started, such as the commands it runs, then removes the files it was started with.
		An engine that ends it on the core's loop returns the future of its end. """
		stp.kill_process_tree(self.pid())
		for file in (self.settings, self.prompt):
			file.unlink(missing_ok=True)


# Functions
def forget_files() -> None:
	""" Removes the settings and prompts of the sessions a past run left, such as one that crashed. """
	(APP_DATA / "session_prompt.md").unlink(missing_ok=True)
	for file in (APP_DATA / "sessions").glob("*.*"):
		file.unlink(missing_ok=True)

