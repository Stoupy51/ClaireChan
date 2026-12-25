""" Runs the app, starts it again when it quits to apply a change to its code, and puts that change aside if it then fails to start.

It imports nothing of the app, which the hidden session may have broken.
"""
# Imports
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import stouputils as stp
from stouputils.typing import JsonDict

# Constants
READY: str = "ready\n"
""" Last line the app writes once started. The lines up to it are relayed to `clairechan`, which returns on it. """
RESTART: int = 3
""" Exit code of an app quitting to be started again on its changed code. """
MAX_CRASHES: int = 3
""" Crashes in a row, of an app that had got ready, after which the launcher gives up instead of looping. """
CHANGED: str = "changed: "
""" Start of the line an app quitting with `RESTART` writes, then the JSON `{"files": [...], "since": commit}` of the change. """
# The folder of paths.APP_DATA, written again as the launcher imports nothing of the app: the server, where APPDATA is unset, tests it
LAUNCHER_LOG: Path = Path(os.environ.get("APPDATA") or Path.home() / ".local" / "share") / "ClaireChan" / "launcher.log"
""" What became of each run of the app, beside the app's own log: a crash that kills the app leaves nothing in that one. """
SET_ASIDE: str = "CLAIRECHAN_SET_ASIDE"
""" Variable giving an app the names of the files whose change broke the app before it, and was put aside. """


# Functions
def role_python(role: str) -> str:
	""" The Python that runs a role, its `Claire <role>` copy from `scripts/name_processes.py` when there is one. """
	named = Path(sys.executable).with_name(f"Claire {role}.exe")
	return str(named if named.exists() else sys.executable)


def main() -> None:
	""" Runs the app until it quits for good, or fails to start on code that is not a change it can put aside. """
	logging.basicConfig(filename=LAUNCHER_LOG, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
	files: list[str] = []
	since = ""
	# Each process that loads numpy reserves some 30 MB per core otherwise, for large matrix products the app never makes
	env = os.environ | {"OPENBLAS_NUM_THREADS": "1"}
	relay = True
	crashes = 0
	while True:
		ready, change, code = run_app(env, relay=relay)
		relay = relay and not ready
		crashes = crashes + 1 if ready and not change and code != 0 else 0
		env.pop(SET_ASIDE, None)
		if change:
			files, since = change["files"], change["since"]
		elif not ready and files:
			set_aside(files, since)
			env[SET_ASIDE] = ", ".join(Path(file).name for file in files)
			files = []
		elif not crashes or crashes >= MAX_CRASHES:
			return


def run_app(env: dict[str, str], *, relay: bool) -> tuple[bool, JsonDict, int]:
	""" Runs the app until it quits, relaying its lines up to `READY` when `relay` is set.

	Returns:
		Whether it got ready, the change it quit to apply, empty for none, and its exit code.
	"""
	app = subprocess.Popen(
		[role_python("Core"), "-m", "clairechan.app"], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
		text=True, env=env, creationflags=subprocess.CREATE_NO_WINDOW,
	)
	assert app.stdout
	ready = False
	change: JsonDict = {}
	for line in app.stdout:
		if line.startswith(CHANGED):
			change = json.loads(line.removeprefix(CHANGED))
		elif relay and not ready:
			print(line, end="", flush=True)
		ready = ready or line == READY
	code = app.wait() & 0xFFFFFFFF
	logging.info("App exited with code %#x, ready=%s, change announced=%s", code, ready, bool(change))
	return ready, change, code


def set_aside(files: list[str], since: str) -> None:
	""" Undoes the hidden session's change to `files`: stashing what it left uncommitted, reverting its commits after `since`. """
	repository = Path(files[0]).parent
	try:
		git(repository, "rev-parse", "--is-inside-work-tree")
	except (RuntimeError, OSError):
		logging.info("Not put aside, as no git clone holds it: %s", ", ".join(files))
		return
	if git(repository, "status", "--porcelain", "--", *files):
		git(repository, "stash", "push", "--include-untracked", "--message", "ClaireChan: a change that broke the app", "--", *files)
	if commits := git(repository, "rev-list", f"{since}..HEAD", "--", *files).split():
		git(repository, "revert", "--no-edit", *commits)


def git(repository: Path, *arguments: str) -> str:
	""" The output of a git command run in the repository holding the `repository` folder. """
	return stp.run_git_command(list(arguments), repository)


if __name__ == "__main__":
	main()

