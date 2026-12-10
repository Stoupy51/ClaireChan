""" Who may act on which application: what the config and the user's word let her do, and the program of a process. """
# Imports
import ctypes
import os
import time
from ctypes import windll, wintypes
from pathlib import Path

from clairechan.config import Config
from clairechan.i18n import tr

# Constants
APPROVAL_S: float = 600.0
""" How long the user's yes to acting in an application lasts. """
GRANTED: dict[str, float] = {}
""" When the user's spoken permission to act in an application the config only lets her read runs out. """
NEVER: frozenset[str] = frozenset({"windowsterminal.exe", "openconsole.exe", "conhost.exe", "cmd.exe", "powershell.exe", "pwsh.exe"})
""" Terminals, which would give her a shell outside Claude Code's permissions, whatever the config says. """
PROCESS_QUERY_LIMITED_INFORMATION: int = 0x1000


# Functions
def access(pid: int) -> tuple[str, str]:
	""" The file name of the process's program in lower case, and what she may do in it: "read", "act", or "" for nothing. """
	app = executable(pid)
	return app, "" if pid == os.getpid() or app in NEVER else level(app)


def level(app: str) -> str:
	""" What the config lets her do in this program, "act" while the user's spoken permission lasts for a program set to "read". """
	configured = Config.load().apps.get(app, "")
	return "act" if configured == "read" and GRANTED.get(app, 0.0) > time.monotonic() else configured


def allow_acting(application: str) -> str:
	""" Lets her act for `APPROVAL_S` in an application the config only lets her read. """
	app = application.strip().lower().removesuffix(".exe") + ".exe"
	configured = Config.load().apps.get(app, "")
	if configured != "read":
		return tr(f"{app} is not set to read in the config.", f"{app} n'est pas en lecture dans la config.")
	GRANTED[app] = time.monotonic() + APPROVAL_S
	minutes = round(APPROVAL_S / 60)
	return tr(f"Done, I can act in {app} for {minutes} min.", f"C'est fait, je peux agir dans {app} pendant {minutes} min.")


def executable(pid: int) -> str:
	process = windll.kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, 0, pid)
	path = ctypes.create_unicode_buffer(1024)
	windll.kernel32.QueryFullProcessImageNameW(process, 0, path, ctypes.byref(wintypes.DWORD(len(path))))
	windll.kernel32.CloseHandle(process)
	return Path(path.value).name.lower()

