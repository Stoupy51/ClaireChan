""" The interactive `claude` the app runs in a hidden pseudo-terminal, for the remote control mode and to write to a child session:
what the app types into it, and what it recognises on the screen it draws back. """
# Imports
import re
from contextlib import suppress
from itertools import pairwise

import psutil
import pyte

# Constants
UTF8: tuple[str, ...] = ("cmd.exe", "/c", "chcp", "65001", ">nul", "&&")
""" Put before the command: without it the pseudo console feeds Claude Code accented letters in cp850. """
PASTE: str = "\x1b[200~{}\x1b[201~"
""" A text typed as one paste, so that its new lines submit nothing. """
RULE: str = chr(0x2500)
""" Draws the line over the prompt box. """
PROMPT: str = chr(0x276F)
""" Starts the line the user types on, and the chosen option of a dialog. In the app's hidden terminal it is a plain `>`. """
SESSION_URL: re.Pattern[str] = re.compile(r"https://claude\.ai/code/session_\w+")
RESUME_DIALOG: str = "Resume full session as-is"
""" Option of the dialog Claude Code shows when it resumes a large session after a long pause. """
ACCOUNT_DIALOG: re.Pattern[str] = re.compile(
	r"^ *(?:This session belongs to another account|Copy this session to \S+\?) *\n(?:.*\n)*?"
	rf" *[{PROMPT}>] (Exit Claude Code|Change login|Copy to|Go Back|Continue)\b",
	re.MULTILINE,
)
""" The dialog Claude Code answers a prompt with when another account wrote the session, then its confirmation, each up to its
chosen option. """
UP, DOWN, ENTER = "\x1b[A", "\x1b[B", "\r"
ACCOUNT_KEYS: dict[str, str] = {
	"Exit Claude Code": DOWN, "Change login": DOWN, "Copy to": ENTER, "Go Back": UP, "Continue": ENTER,
}
""" The key that leads from each option of those dialogs to the copy of the session to this account. """
PASTE_DELAY_MS: int = 400
""" Pause between the text and Enter, so the TUI takes the text as one paste before submitting it. """
FLAGS: tuple[str, ...] = (
	"--remote-control", "--permission-mode", "--model", "--mcp-config", "--allowedTools", "--settings",
	"--append-system-prompt", "--resume", "--session-id", "--add-dir", "--effort", "--autocompact",
)
""" The options `claude` is started with in this mode, which its `--help` must still list. """
BULLET: str = chr(0x2022)
""" Starts the notice over the prompt box, unlike the bullet of a reply, which may quote it. """
BLOCKED: re.Pattern[str] = re.compile(
	rf"^{BULLET} Blocked by auto mode: (.+)\n((?:  .*\n)+?)  .*ctrl\+x o to allow once", re.MULTILINE
)
""" The notice Claude Code ends a turn with over a call auto mode blocked: why, the call, then the keys that answer it. """
ALLOW_ONCE: str = "\x18o"
""" The keys that have Claude retry that call once, adding no permission rule. No key refuses it. """
ESCAPE: str = "\x1b"
""" Interrupts the running turn without its Stop hook, and drops a typed prompt that started none. """
BACKGROUND: str = "\x02"
""" Ctrl+B: the commands and agents the turn waits for go on in the background. Without any, it moves the cursor of the prompt box. """
NAME: str = "ClaireChan"
""" Her sessions' name in the Code list of Claude's apps, followed by the conversation's title when it has one. """


# Classes
class Screen(pyte.Screen):
	""" What a hidden terminal shows, rebuilt from its output, as Claude Code only draws again the characters that change.

	>>> screen = Screen(4, 1)
	>>> pyte.Stream(screen).feed("中\\x1b[1;1Ha")
	>>> screen.text().rstrip()
	'a'
	"""
	def __init__(self, columns: int, lines: int) -> None:
		super().__init__(columns, lines)
		self.shown = [""] * lines
		""" The text of each line, as last read. """

	def text(self) -> str:
		""" Its lines, of which only those drawn since the last call are read again, from their cells:
		`display` raises on what is left of a wide character written over. """
		# A combining accent drawn at the start of a line changes the end of the line above, which pyte does not mark
		for y in self.dirty | {y - 1 for y in self.dirty if y}:
			self.shown[y] = "".join(self.buffer[y][x].data for x in range(self.columns))
		self.dirty.clear()
		return "\n".join(self.shown)


# Functions
def session_name(title: str) -> str:
	""" The session's name in Claude's apps: `NAME`, then the title, without the characters cmd.exe would read as its own syntax.

	>>> session_name(""), session_name("Météo & 100% (demain)")
	('ClaireChan', 'ClaireChan - Météo 100 demain')
	"""
	cleaned = re.sub(r"\s+", " ", re.sub(r"[^\w '.,-]", "", title)).strip()
	return f"{NAME} - {cleaned}" if cleaned else NAME


def lower_priority(pid: int) -> None:
	""" Puts a terminal just started below the user's programs, as the tests and builds its `claude` runs inherit it. """
	with suppress(psutil.Error):
		psutil.Process(pid).nice(psutil.BELOW_NORMAL_PRIORITY_CLASS)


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

	>>> takes_input(f"{RULE * 3} name {RULE}\\n{PROMPT} "), takes_input(f"{RULE * 3}\\n> ")
	(True, True)
	>>> takes_input(f"Do you want to proceed?\\n{PROMPT} 1. Yes")
	False
	"""
	return any(above.startswith(RULE) and line.startswith((PROMPT, ">")) for above, line in pairwise(screen.splitlines()))


def asks(screen: str) -> bool:
	""" Whether the screen shows a dialog about a tool call, a permission or a question, which `ESCAPE` refuses. """
	return "esc to cancel" in bottom(screen, 3).lower()


def offers_yes(screen: str) -> bool:
	""" Whether the dialog shown allows a single call with its first option, the one chosen.

	>>> offers_yes(f" Do you want to proceed?\\n {PROMPT} 1. Yes\\n   2. No\\n tab to amend, esc to cancel")
	True
	>>> offers_yes(f" Would you like to proceed?\\n {PROMPT} 1. Yes, and use auto mode\\n   2. No\\n esc to cancel")
	False
	"""
	return asks(screen) and re.search(rf"^ *[{PROMPT}>] 1\. Yes *$", screen, re.MULTILINE) is not None


def ready_url(screen: str, account_choice: str | None) -> str | None:
	""" Remote Control's address once the session takes prompts, None before.
	It is empty for a session just copied from another account, which shows none.

	Args:
		account_choice: The last option chosen in the dialogs of `ACCOUNT_KEYS`, None when none was shown.

	>>> box = f"{RULE * 3}\\n{PROMPT} "
	>>> ready_url(box, "Continue"), ready_url(box, None) is None
	('', True)
	"""
	return session_url(screen) or ("" if account_choice == "Continue" and takes_input(screen) else None)


def blocked_call(screen: str) -> tuple[str, str] | None:
	""" Why auto mode blocked the call the screen offers to allow, and that call, None when it offers nothing.

	>>> blocked_call(f"{BULLET} Blocked by auto mode: Destructive  \\n  bash probe.sh  \\n  ctrl+x o to allow once")
	('Destructive', 'bash probe.sh')
	>>> blocked_call(f"  {BULLET} Blocked by auto mode: quoted\\n  ls\\n  ctrl+x o to allow once") is None
	True
	"""
	if not (match := BLOCKED.search(screen)):
		return None
	return match[1].strip(), "\n".join(line.strip() for line in match[2].splitlines())


def asks_to_resume(screen: str) -> bool:
	""" Whether the screen shows the dialog that Enter answers with its first option, "Resume from summary". """
	return RESUME_DIALOG in screen


def account_choice(screen: str) -> str | None:
	""" The option chosen in the dialogs about a session of another account, a key of `ACCOUNT_KEYS`, None when none is shown.

	>>> dialog = "  This session belongs to another account\\n  {} Exit Claude Code\\n  {} Copy to a@b.c and continue"
	>>> account_choice(dialog.format(PROMPT, " ")), account_choice(dialog.format(" ", PROMPT))
	('Exit Claude Code', 'Copy to')
	>>> account_choice(f"{PROMPT} Copy to a@b.c and continue") is None
	True
	"""
	return match[1] if (match := ACCOUNT_DIALOG.search(screen)) else None

