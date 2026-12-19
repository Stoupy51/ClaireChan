""" Claude Code as the app reaches it: the only package that knows the formats it writes and reads.

A Claude subscription works only in Claude Code and on claude.ai, so the app drives the real `claude` command and never the API.
"""
# Imports
import json
import logging
import os
import re
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

from clairechan.paths import APP_DATA, ROOT

# Constants
CONFIG: Path = Path.home() / ".claude"
""" Where Claude Code keeps its login, settings and transcripts, unless `CONFIG_VAR` names another folder. """
CONFIG_VAR: str = "CLAUDE_CONFIG_DIR"
""" The environment variable that gives Claude Code another folder of its own, and so another account. """
TOKEN_VAR: str = "CLAUDE_CODE_OAUTH_TOKEN"
""" The environment variable of a long-lived login from `claude setup-token`, for a service with nobody to sign in again. """
INSTRUCTIONS: Path = CONFIG / "claire" / "CLAUDE.md"
""" The user's personal instructions, which only her sessions read, in the `~/.claude` every machine shares through git. """
REPORTS: str = next(
	(f"~/.claude/{name}" for name in ("claire/reports.md", "skills/reports/SKILL.md") if (CONFIG / name).exists()),
	"~/.claude/claire/reports.md",
)
""" The user's format for the report of a child session: next to `INSTRUCTIONS`, or the skill all their sessions may load. """
PROJECTS: Path = CONFIG / "projects"
""" Where Claude Code keeps the transcripts of every session, under a folder per project. """
SESSION_ID: Path = APP_DATA / "session_id"
""" The conversation her voice talks to, whose context and agents the actions read. """
HOME: Path = APP_DATA / "home"
""" The folder the hidden session works in. """
NESTED_SESSION_VARS: tuple[str, ...] = (
	"CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID", "CLAUDE_CODE_CHILD_SESSION",
	"CLAUDE_CODE_MESSAGING_SOCKET", "CLAUDE_CODE_MESSAGING_TOKEN", "CLAUDE_PID", "CLAUDE_CODE_BRIDGE_SESSION_ID",
)
""" Set when the app runs inside another Claude Code session; a `claude` started with them refuses to start nested,
or joins that session's Remote Control instead of starting its own. """

NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)
""" How a `claude` the app starts on Windows opens no console window, nothing elsewhere. """
PROBE_FLAGS: int = NO_WINDOW | getattr(subprocess, "IDLE_PRIORITY_CLASS", 0)
""" How the probes and the child sessions start their program: low priority, so that checking an update or a long job
never slows the app or the user's games, nor what the program starts. """
GIT_BIN: Path | None = next(
	(root / "bin" for root in Path(shutil.which("git") or "").parents if (root / "bin" / "bash.exe").exists()), None,
)
""" The `bin` folder of Git for Windows, whose `bash.exe` an agent needs ahead of the WSL launcher that `System32` holds. """
MODELS: tuple[str, ...] = ("opus", "sonnet", "fable", "haiku")
VERSIONS: dict[str, str] = {"opus": "5.5", "sonnet": "5.5", "fable": "5.2", "haiku": "5.5"}
""" The version each of `MODELS` resolves to today, which the page shows beside its name. """
ADVISORS: tuple[str, ...] = ("opus", "fable")
""" The advisors the page offers, which `claude --advisor` takes beside a session's model. """
MODEL: re.Pattern[str] = re.compile(r"[a-z0-9][a-z0-9._-]{0,127}")
""" A model's name as `claude --model` or Codex take it, `opus` or `gpt-6.3-astra`, safe on a line cmd.exe reads. """
EFFORTS: tuple[str, ...] = ("low", "medium", "high", "xhigh", "max")
""" The levels `claude --effort` takes. """
AUTOCOMPACT_RANGE: range = range(100_000, 1_000_001)
""" The tokens `claude --autocompact` takes, from its minimum to the largest window of a model. """
NOTES_OPEN: str = "\n\n(Since your last turn:\n"
""" Opens what the app adds to a prompt for the model alone, after the words of whoever wrote it: the sister sessions that ended. """
PASTE_BLOCK: re.Pattern[str] = re.compile(r'\n*<pasted_content id="(\w+)">\n?(.*?)\n?</pasted_content id="\1">\n*', re.DOTALL)
""" The block Claude Code wraps a long or multi-line paste in, which the prompt it echoes to the hooks keeps. """


# Classes
@dataclass(frozen=True)
class Choice:
	""" The model and effort picked on the hub for a conversation, each empty for the default of the machine that runs it. """
	model: str = ""
	effort: str = ""
	reviewer: str = ""
	autocompact: int = 0
	""" The tokens the context fills before Claude Code compacts it, 0 for the default of the session. """
	advisor: str = ""
	""" The model Claude Code consults mid-turn, empty for none. """

	@classmethod
	def offered(cls, model: str, effort: str, reviewer: str = "", autocompact: int = 0, advisor: str = "") -> Choice:
		""" A model and effort, each left out when it is not a valid one, as they reach a line cmd.exe reads.

		>>> Choice.offered("gpt-6.3-astra", "high & del *").effort, Choice.offered("x & del *", "max").model
		('', '')
		>>> Choice.offered("opus", "", autocompact=300_000).autocompact, Choice.offered("opus", "", autocompact=5).autocompact
		(300000, 0)
		"""
		return cls(
			model if MODEL.fullmatch(model) else "", effort if effort in EFFORTS else "",
			reviewer if reviewer in ("auto_review", "user") else "", autocompact if autocompact in AUTOCOMPACT_RANGE else 0,
			advisor if advisor in ADVISORS else "",
		)

	def options(self, default_model: str) -> list[str]:
		""" The options of `claude` that apply it. """
		effort = ["--effort", self.effort] if self.effort else []
		window = ["--autocompact", str(self.autocompact)] if self.autocompact else []
		advisor = ["--advisor", self.advisor] if self.advisor else []
		return ["--model", self.model if is_claude(self.model) else default_model, *effort, *window, *advisor]


# Functions
def is_claude(model: str) -> bool:
	return model in MODELS or model.startswith("claude-")


def effort(model: str, config: Path | None = None) -> str:
	""" The effort Claude Code answers `model` with on the account of `config`, empty for its default one: the settings'
	`modelSettings` entry of that model wins over their `effortLevel`. """
	try:
		settings = json.loads(((config or CONFIG) / "settings.json").read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return ""
	per_model = settings.get("modelSettings", {}).get(model, {})
	return str(per_model.get("effortLevel") or settings.get("effortLevel") or "")


def environment(config: Path | None = None, token: Path | None = None, folder: str | Path | None = None) -> dict[str, str]:
	""" The environment of an agent the app starts, with Git's `bash` first on its `PATH`, without `NESTED_SESSION_VARS`,
	on the account of `config` when given, signed in with the token of `claude setup-token` that the file `token` holds,
	when given. An agent working in `folder` inside this repository never has `uv` sync it, which the running app lives in. """
	variables = {name: value for name, value in os.environ.items() if name not in NESTED_SESSION_VARS}
	if GIT_BIN:
		variables["PATH"] = f"{GIT_BIN}{os.pathsep}{variables['PATH']}"
	if folder and Path(folder).resolve().is_relative_to(ROOT):
		variables["UV_NO_SYNC"] = "1"
	if config:
		variables[CONFIG_VAR] = str(config)
	if token and token.exists():
		variables[TOKEN_VAR] = token.read_text(encoding="utf-8").strip()
	elif token:
		logging.getLogger("clairechan").warning("No token in %s: the account signs in from its config folder", token)
	return variables


def instructions() -> str:
	""" The user's personal instructions for her sessions, empty when this machine has none. """
	return INSTRUCTIONS.read_text(encoding="utf-8").strip() if INSTRUCTIONS.exists() else ""


def run(
	*arguments: str, cwd: str | Path | None = None, timeout: int = 60, creationflags: int = NO_WINDOW,
	env: dict[str, str] | None = None,
) -> subprocess.CompletedProcess[str]:
	""" Runs `claude` to its end with the arguments, never waiting for input. """
	return subprocess.run(
		["claude", *arguments], cwd=cwd, env=env or environment(folder=cwd), stdin=subprocess.DEVNULL, capture_output=True, text=True,
		encoding="utf-8", timeout=timeout, creationflags=creationflags, check=False,
	)


def unwrap_pastes(prompt: str) -> str:
	r""" The prompt with each paste block replaced by the text it holds.

	>>> unwrap_pastes('\n\n<pasted_content id="7fdb">\nLance les tests (pictures: a.png)\n</pasted_content id="7fdb">\n')
	'Lance les tests (pictures: a.png)'
	"""
	return PASTE_BLOCK.sub(r"\2", prompt)

