""" Where the dream's memory repository, its own folder and its state lie, and how they are read. """
# Imports
import json
import subprocess
from pathlib import Path

from stouputils.typing import JsonDict

from clairechan.paths import APP_DATA

# Constants
REPO: Path = Path.home() / ".claude"
""" The git repository whose `memory` folder every session reads and writes, on its branch `main`. """
HOME: Path = APP_DATA / "dream"
""" The folder the dream session works in, outside any git repository, so that Claude Code gives it no worktree to commit from. """
STATE: Path = APP_DATA / "dream.json"
""" `offsets`, the byte each transcript was read up to, by its path, `read`, the offsets of the dream under way,
which become `offsets` once it is done, `measures`, its `measures.Pass`, which then joins `passes`,
and `rejected`, the proposals refused, with the reason. """


# Functions
def read_state() -> JsonDict:
	return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def git(folder: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
	""" A git command run in a folder of the memory's repository, whose failure is the caller's to read. """
	return subprocess.run(
		["git", *arguments], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
		creationflags=subprocess.CREATE_NO_WINDOW, check=False,
	)

