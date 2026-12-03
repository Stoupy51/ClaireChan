""" The interactive `claude --remote-control` of the remote control mode: what the app types into its hidden pseudo-terminal,
and what it recognises on the screen it draws back. """
# Imports
import re

# Constants
SESSION_URL: re.Pattern[str] = re.compile(r"https://claude\.ai/code/session_\w+")
RESUME_DIALOG: str = "Resume full session as-is"
""" Option of the dialog Claude Code shows when it resumes a large session after a long pause. """
PASTE_DELAY_MS: int = 400
""" Pause between the text and Enter, so the TUI takes the text as one paste before submitting it. """
FLAGS: tuple[str, ...] = (
	"--remote-control", "--permission-mode", "--model", "--agents", "--mcp-config", "--allowedTools", "--settings",
	"--append-system-prompt", "--resume", "--session-id", "--add-dir",
)
""" The options `claude` is started with in this mode, which its `--help` must still list. """


# Functions
def session_url(screen: str) -> str | None:
	""" The address Remote Control prints once the session is ready for prompts.

	>>> session_url("Remote Control active https://claude.ai/code/session_01AbC · /exit")
	'https://claude.ai/code/session_01AbC'
	>>> session_url("Starting") is None
	True
	"""
	return match.group() if (match := SESSION_URL.search(screen)) else None


def bottom(screen: str, count: int = 12) -> str:
	""" The last lines the screen shows, where Claude Code draws a dialog that waits for an answer.

	>>> bottom("a\\n   \\nb  \\nc", count=2)
	'b\\nc'
	"""
	return "\n".join([line.rstrip() for line in screen.splitlines() if line.strip()][-count:])


def asks_to_resume(screen: str) -> bool:
	""" Whether the screen shows the dialog that Enter answers with its first option, "Resume from summary". """
	return RESUME_DIALOG in screen

