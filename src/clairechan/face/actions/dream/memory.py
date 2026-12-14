""" Where the dream's memory repository, its own folder and its state lie, and how they are read. """
# Imports
import json
import subprocess
from functools import cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
from types import ModuleType

from stouputils.typing import JsonDict

from clairechan.paths import APP_DATA

# Constants
REPO: Path = Path.home() / ".claude"
""" The git repository whose `memory` folder every session reads and writes, on its branch `main`. """
HOOKS: Path = Path.home() / ".claude" / "hooks"
""" Where the user's Claude Code hooks lie, one of which tells a folder's kind of project. """
HOME: Path = APP_DATA / "dream"
""" The folder the dream session works in, outside any git repository, so that Claude Code gives it no worktree to commit from. """
STATE: Path = APP_DATA / "dream.json"
""" `offsets`, the byte each transcript was read up to, by its path, `read`, the offsets of the dream under way,
which become `offsets` once it is done, `measures`, its `measures.Pass`, which then joins `passes`,
and `rejected`, the proposals refused, with the reason. """


# Functions
@cache
def hook() -> ModuleType:
	""" The hook that names a session's memories by its project, which the measures group tasks by too. """
	spec = spec_from_file_location("project_memory", HOOKS / "project_memory.py")
	assert spec and spec.loader
	module = module_from_spec(spec)
	spec.loader.exec_module(module)
	return module


def project_tags(folder: Path) -> set[str]:
	""" What the files of the project holding `folder` say it is, as the hook tags it. """
	tags: set[str] = hook().project_tags(folder)
	return tags


def read_state() -> JsonDict:
	return json.loads(STATE.read_text(encoding="utf-8")) if STATE.exists() else {}


def git(folder: Path, *arguments: str) -> subprocess.CompletedProcess[str]:
	""" A git command run in a folder of the memory's repository, whose failure is the caller's to read. """
	return subprocess.run(
		["git", *arguments], cwd=folder, stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8",
		creationflags=subprocess.CREATE_NO_WINDOW, check=False,
	)

