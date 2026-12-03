""" Claude Code as the app reaches it: the only package that knows the formats it writes and reads. """
# Imports
import os
import subprocess
from pathlib import Path

from clairechan.config import APP_DATA

# Constants
CONFIG: Path = Path.home() / ".claude"
""" Where Claude Code keeps its login, settings and transcripts, unless `CONFIG_VAR` names another folder. """
CONFIG_VAR: str = "CLAUDE_CONFIG_DIR"
""" The environment variable that gives Claude Code another folder of its own, and so another account. """
INSTRUCTIONS: Path = CONFIG / "claire" / "CLAUDE.md"
""" The user's personal instructions, which only her sessions read, in the `~/.claude` every machine shares through git. """
REPORTS: str = next(
	(f"~/.claude/{name}" for name in ("claire/reports.md", "rules/reports.md") if (CONFIG / name).exists()),
	"~/.claude/claire/reports.md",
)
""" The user's format for the report of a child session: next to `INSTRUCTIONS`, or among the rules all their sessions read. """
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
""" How the probes start `claude`: low priority, so that checking an update never slows the app or the user's games. """


# Functions
def environment(config: Path | None = None) -> dict[str, str]:
	""" The environment of a `claude` the app starts, without `NESTED_SESSION_VARS`, on the account of `config` when given. """
	variables = {name: value for name, value in os.environ.items() if name not in NESTED_SESSION_VARS}
	if config:
		variables[CONFIG_VAR] = str(config)
	return variables


def instructions() -> str:
	""" The user's personal instructions for her sessions, empty when this machine has none. """
	return INSTRUCTIONS.read_text(encoding="utf-8").strip() if INSTRUCTIONS.exists() else ""


def run(
	*arguments: str, cwd: str | Path | None = None, timeout: int = 60, creationflags: int = NO_WINDOW,
) -> subprocess.CompletedProcess[str]:
	""" Runs `claude` to its end with the arguments, never waiting for input. """
	return subprocess.run(
		["claude", *arguments], cwd=cwd, env=environment(), stdin=subprocess.DEVNULL, capture_output=True, text=True,
		encoding="utf-8", timeout=timeout, creationflags=creationflags,
	)

