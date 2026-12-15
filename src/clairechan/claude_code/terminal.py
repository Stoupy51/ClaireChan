""" The interactive `claude` the app runs in a hidden pseudo-terminal, for the remote control mode and to write to a child session:
what the app types into it, and what it recognises on the screen it draws back. """
# Imports
import re
from itertools import pairwise

# Constants
UTF8: tuple[str, ...] = ("cmd.exe", "/c", "chcp", "65001", ">nul", "&&")
""" Put before the command: without it the pseudo console feeds Claude Code accented letters in cp850. """
PASTE: str = "\x1b[200~{}\x1b[201~"
""" A text typed as one paste, so that its new lines submit nothing. """
RULE: str = chr(0x2500)
""" Draws the line over the prompt box. """
PROMPT: str = chr(0x276F)
""" Starts the line the user types on, and the chosen option of a dialog. """
SESSION_URL: re.Pattern[str] = re.compile(r"https://claude\.ai/code/session_\w+")
RESUME_DIALOG: str = "Resume full session as-is"
""" Option of the dialog Claude Code shows when it resumes a large session after a long pause. """
PASTE_DELAY_MS: int = 400
""" Pause between the text and Enter, so the TUI takes the text as one paste before submitting it. """
FLAGS: tuple[str, ...] = (
	"--remote-control", "--permission-mode", "--model", "--mcp-config", "--allowedTools", "--settings",
	"--append-system-prompt", "--resume", "--session-id", "--add-dir", "--effort", "--autocompact",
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


def takes_input(screen: str) -> bool:
	""" Whether the screen shows the prompt box, right under its rule, which the chosen option of a dialog is not.

	>>> takes_input(f"{RULE * 3} name {RULE}\\n{PROMPT} ")
	True
	>>> takes_input(f"Do you want to proceed?\\n{PROMPT} 1. Yes")
	False
	"""
	return any(above.startswith(RULE) and line.startswith(PROMPT) for above, line in pairwise(screen.splitlines()))


def asks_to_resume(screen: str) -> bool:
	""" Whether the screen shows the dialog that Enter answers with its first option, "Resume from summary". """
	return RESUME_DIALOG in screen

