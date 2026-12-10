""" The `clairechan` command, which starts the app in the background, and the name the running app answers to.

The app runs in the process of `python -m clairechan.app`, which the launcher starts and starts again after a change to its code.
That process holds her core (`core.py`), her Claude Code sessions (`sessions/`) and her link to the hub.
"""
# Imports
import os
import subprocess

import stouputils as stp

from clairechan import launcher
from clairechan.config import Config
from clairechan.console import enable_colors
from clairechan.launcher import READY
from clairechan.paths import LOG_FILE

# Constants
INSTANCE_NAME: str = "ClaireChan"
""" Local server of the running app: a new one connects to it to have it quit. """
PIPES: str = "\\\\.\\pipe\\"
""" Where Windows lists the named pipes, the local server among them, without connecting to them. """


# Functions
def main() -> None:
	""" Starts the app in the background and returns once it reports it is ready, so no console window stays open. """
	enable_colors()
	if INSTANCE_NAME in os.listdir(PIPES):
		stp.progress("ClaireChan is already running: shutting it down first, after it compacts its session when that is large...")
	stp.progress("Starting ClaireChan, which takes about 15 s...")
	# A gui-script would not do: uv makes the venv's pythonw.exe a copy of the console python.exe, which opens a window
	app = subprocess.Popen(
		[launcher.role_python("Launcher"), "-m", "clairechan.launcher"],
		stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
		text=True, creationflags=subprocess.CREATE_NO_WINDOW,
	)
	assert app.stdout
	for line in app.stdout:
		if line == READY:
			stp.info(f'Say "Hey {Config.load().name}, ..." to ask her something, and quit her from her tray icon.')
			return
		print(line, end="", flush=True)
	stp.error(f"ClaireChan stopped while starting, see {stp.CYAN}{LOG_FILE}")

