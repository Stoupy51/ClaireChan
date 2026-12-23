""" Child sessions started with `claude --bg`: the line it prints, the list `claude agents` gives,
and the command that opens one in a terminal. """
# Imports
import json
import re
import subprocess
from collections.abc import Mapping
from itertools import pairwise
from pathlib import Path

import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.claude_code import MODELS, Choice, environment, run

# Constants
STARTED: re.Pattern[str] = re.compile(r"backgrounded\W+(?P<id>[0-9a-f]+)")
""" The line `claude --bg` prints, such as "backgrounded · c63df584 · Name". """
ROW_KEYS: tuple[str, ...] = ("kind",)
BACKGROUND_KEYS: tuple[str, ...] = ("id", "sessionId", "state")
""" What a row of a background session has on top of `ROW_KEYS`. """
ENDED: tuple[str, ...] = ("done", "failed", "stopped")
""" The `state` of a background session that will not work again, the others being "working" and "blocked". """
FLAGS: tuple[str, ...] = ("--bg", "--name", "--model", "--effort", "--settings")
""" The options of `claude --bg` the app passes, which `claude --help` must still list. """
ATTACH: tuple[str, ...] = ("claude", "attach")
""" Followed by a child's id, opens it in the terminal, which it keeps running without. """
ATTACH_HELP: str = "attach <id"
""" What `claude attach --help` says while the command exists. """
RESPAWN_HELP: str = "respawn <id"
""" What `claude respawn --help` says while the command exists, which restarts a child on its conversation. """
ALL_HELP: str = "--all"
""" The option of `claude agents` that also lists the background sessions with no process. """


# Functions
def started_id(output: str) -> str | None:
	""" The id of the child `claude --bg` started, None when its output does not say it did.

	>>> started_id("backgrounded · c63df584 · Name")
	'c63df584'
	>>> started_id("error: unknown option") is None
	True
	"""
	return match["id"] if (match := STARTED.search(output)) else None


def rows(creationflags: int = subprocess.CREATE_NO_WINDOW, *, config: Path | None = None, ended: bool = False) -> list[JsonDict]:
	""" Every session `claude agents` lists for the account of `config`, which has a daemon and a list of its own.

	Args:
		ended: Also the background sessions with no process, as after a reboot of the PC: `claude attach` starts one again
			with the options it had, and one cut in the middle of a turn has "failed" as its `state`.
	"""
	env = environment(config) if config else None
	every = ("--all",) if ended else ()
	return json.loads(run("agents", "--json", *every, creationflags=creationflags, env=env).stdout)


def sessions(
	creationflags: int = subprocess.CREATE_NO_WINDOW, *, config: Path | None = None, ended: bool = False,
) -> dict[str, JsonDict]:
	""" What `claude agents` tells about each background session, its `state` and `sessionId` among it, by id. """
	return {row["id"]: row for row in rows(creationflags, config=config, ended=ended) if row["kind"] == "background"}


def awake(row: JsonDict) -> bool:
	""" Whether a background session works now, or waits for a permission in the middle of its turn.

	>>> awake({"state": "working", "status": "busy"}), awake({"state": "blocked", "status": "waiting"})
	(True, True)
	>>> awake({"state": "blocked", "status": "idle"}), awake({"state": "blocked"}), awake({"state": "done"})
	(False, False, False)
	"""
	return row.get("state") == "working" or (row.get("state") == "blocked" and row.get("status") == "waiting")


def job_file(child_id: str, env: Mapping[str, str]) -> Path:
	""" Where the daemon of the account of `env` keeps a background session, `respawnFlags` among it:
	the options `claude respawn` starts it with again. """
	return Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude") / "jobs" / child_id / "state.json"


@stp.retry(exceptions=PermissionError, max_attempts=5, delay=0.05)
def job_text(file: Path) -> str:
	""" Tried again when refused, as Windows does while Claude Code replaces the file. """
	return file.read_text(encoding="utf-8")


def flags_of(child_id: str, env: Mapping[str, str]) -> list[str]:
	""" The options a child runs with, those picked inside it among them, empty when this account keeps no job of it. """
	file = job_file(child_id, env)
	return json.loads(job_text(file))["respawnFlags"] if file.exists() else []


def settings_of(child_id: str, env: Mapping[str, str]) -> str:
	""" The `--settings` a child was started with, empty when it was given none. """
	flags = flags_of(child_id, env)
	return flags[flags.index("--settings") + 1] if "--settings" in flags else ""


def choice_of(flags: list[str]) -> Choice:
	""" The model, by its alias, and the effort the options of a child give it.

	>>> choice = choice_of(["--effort", "max", "--model", "claude-opus-5-6"])
	>>> choice.model, choice.effort
	('opus', 'max')
	"""
	given = dict(pairwise(flags))
	model = next((alias for alias in MODELS if alias in given.get("--model", "").split("-")), "")
	return Choice.offered(model, given.get("--effort", ""))


def change_flags(child_id: str, env: Mapping[str, str], choice: Choice) -> None:
	""" Writes what a child runs with next into the options `claude respawn` gives it, as a running one reads none again.
	What the choice leaves empty stays, and so does the exact model of a family the child already runs. """
	given = settings_of(child_id, env)
	file = job_file(child_id, env)
	job = json.loads(job_text(file))
	flags: list[str] = job["respawnFlags"]
	settings = json.dumps((json.loads(given) if given else {}) | {"autoCompactWindow": choice.autocompact})
	changes = {
		"--model": choice.model if choice.model != choice_of(flags).model else "",
		"--effort": choice.effort,
		"--settings": settings if choice.autocompact else "",
	}
	for option, value in changes.items():
		if value and option in flags:
			flags[flags.index(option) + 1] = value
		elif value:
			flags += [option, value]
	with stp.super_open(file, "w") as stream:
		stream.write(json.dumps(job))


def broken_job(child_id: str, env: Mapping[str, str]) -> str | None:
	""" What the app reads of a background session's job that it does not have, None when it has it all. """
	file = job_file(child_id, env)
	return None if file.exists() and "respawnFlags" in json.loads(job_text(file)) else f"no respawnFlags in {file}"


def broken_rows(listed: list[JsonDict]) -> str | None:
	""" What the app reads of the list that a row does not have, None when they have it all. """
	for row in listed:
		wanted = ROW_KEYS + (BACKGROUND_KEYS if row.get("kind") == "background" else ())
		if missing := [key for key in wanted if key not in row]:
			return f"a {row.get('kind')} row has no {missing[0]}"
	return None

