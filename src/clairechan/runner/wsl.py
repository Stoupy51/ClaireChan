""" The hub's `wsl` runner, which the PC app starts in WSL beside itself when `hub.toml` says `wsl = true`,
so that conversations may run in WSL too. It runs this same copy of the code, through `/mnt`, in a venv of its own. """
# Imports
import contextlib
import shlex
import subprocess
from pathlib import PureWindowsPath

from clairechan.claude_code import NO_WINDOW
from clairechan.config import APP_DATA, ROOT

# Constants
RUNNER: str = "clairechan-runner wsl"
LOG_FILE = APP_DATA / "wsl_runner.log"
LOW: int = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
""" How wsl.exe starts, the runner itself being niced inside WSL, so that it never slows the user's games. """
ENVIRONMENT: str = 'UV_PROJECT_ENVIRONMENT="$HOME/.local/share/clairechan/venv" UV_PYTHON=3.14'
""" Its venv stays in WSL, as one under /mnt would be slow and clash with Windows' own `.venv`.
Python 3.15 breaks asyncio's imports in uv's builds, hence 3.14. """


# Functions
def mounted(folder: PureWindowsPath) -> str:
	""" Where WSL sees a folder of Windows.

	>>> mounted(PureWindowsPath(r"D:\\dev\\ClaireChan"))
	'/mnt/d/dev/ClaireChan'
	"""
	return f"/mnt/{folder.drive[0].lower()}{folder.as_posix()[2:]}"


def command(folder: PureWindowsPath) -> list[str]:
	""" The command line that runs the runner of `folder` in the default distribution, uv syncing its venv first.

	>>> print(command(PureWindowsPath("D:/it's here"))[-1].split(" && ")[0])
	cd '/mnt/d/it'"'"'s here'
	"""
	uv = '"$HOME/.local/bin/uv"'
	script = f"cd {shlex.quote(mounted(folder))} && {ENVIRONMENT} exec nice -n 10 {uv} run --no-default-groups {RUNNER}"
	return ["wsl.exe", "-e", "bash", "-lc", script]


def start() -> subprocess.Popen[bytes]:
	""" Starts the runner, after stopping the one a core that crashed may have left running, which would hold the same name. """
	end_runner()
	with LOG_FILE.open("ab") as log:
		return subprocess.Popen(
			command(PureWindowsPath(ROOT)), stdin=subprocess.DEVNULL, stdout=log, stderr=subprocess.STDOUT,
			creationflags=NO_WINDOW | LOW,
		)


def stop(process: subprocess.Popen[bytes]) -> None:
	end_runner()
	process.terminate()


def end_runner() -> None:
	""" Stops the runner inside WSL, which outlives wsl.exe once that is killed. """
	with contextlib.suppress(OSError, subprocess.TimeoutExpired):
		subprocess.run(["wsl.exe", "-e", "pkill", "-f", RUNNER], capture_output=True, timeout=10, check=False, creationflags=NO_WINDOW)

