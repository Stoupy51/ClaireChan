""" Child sessions started with `claude --bg`: the line it prints, the list `claude agents` gives,
and the command that opens one in a terminal. """
# Imports
import json
import re
from collections.abc import Mapping
from contextlib import suppress
from datetime import datetime
from itertools import pairwise
from pathlib import Path

import msgspec
import psutil
import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.claude_code import MODELS, NO_WINDOW, Choice, environment, run

# Constants
STARTED: re.Pattern[str] = re.compile(r"backgrounded\W+(?P<id>[0-9a-f]+)")
""" The line `claude --bg` prints, such as "backgrounded · c63df584 · Name". """
ROW_KEYS: tuple[str, ...] = ("kind",)
BACKGROUND_KEYS: tuple[str, ...] = ("id", "sessionId", "state")
""" What a row of a background session has on top of `ROW_KEYS`. """
JOB_KEYS: tuple[str, ...] = ("respawnFlags", "state", "sessionId", "updatedAt")
""" What is read of the `job_file` of a background session. """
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


# Classes
class Row(msgspec.Struct, frozen=True, rename="camel"):
	""" What `claude agents` tells of a background session. """
	state: str
	session_id: str = ""
	name: str = ""
	status: str = ""
	""" What its process does, "busy", "idle" or "waiting" for a permission, empty when it has none. """
	since: int = 0
	""" When its process took that status, in milliseconds since 1970, another time for each dialog it waits in. """


class Process(msgspec.Struct, frozen=True, rename="camel"):
	""" The file a running session keeps in the `sessions` folder of its account. """
	pid: int
	session_id: str
	status: str = ""
	""" Missing from the file of a `claude -p`. """
	status_updated_at: int = 0
	name: str = ""
	job_id: str = ""
	""" The id of a background session, empty for another. """


class Job(msgspec.Struct, frozen=True, rename="camel"):
	""" What the `job_file` of a background session tells of it, its process ended or not. """
	state: str
	session_id: str
	updated_at: datetime
	name: str = ""
	cwd: str = ""


class Dialog(msgspec.Struct, frozen=True):
	""" What the job of a background session tells of the dialog it waits in. """
	needs: str = ""
	""" Such as "approve Bash: ls", with the whole command on one line, or "answer: " and a question. """
	block: dict[str, object] = {}
	""" The `questions` it asks, without which of them take several answers. """


# Functions
def started_id(output: str) -> str | None:
	""" The id of the child `claude --bg` started, None when its output does not say it did.

	>>> started_id("backgrounded · c63df584 · Name")
	'c63df584'
	>>> started_id("error: unknown option") is None
	True
	"""
	return match["id"] if (match := STARTED.search(output)) else None


def rows(creationflags: int = NO_WINDOW, *, config: Path | None = None) -> list[JsonDict]:
	""" Every session `claude agents` lists for the account of `config`, which has a daemon and a list of its own.
	A background session with no process, as after a reboot of the PC, is among them: `claude attach` starts it again
	with the options it had, and one cut in the middle of a turn has "failed" as its `state`. """
	env = environment(config) if config else None
	return json.loads(run("agents", "--json", "--all", creationflags=creationflags, env=env).stdout)


def sessions(config: Path | None = None) -> dict[str, Row]:
	""" What `claude agents` tells about each background session, by id. """
	return {row["id"]: msgspec.convert(row, Row) for row in rows(config=config) if row["kind"] == "background"}


def live(config: Path | None = None) -> dict[str, Row]:
	""" The rows of `sessions` that have a process, read from the files `claude agents` makes them from:
	each run of that command takes half a second of processor and 150 MB, too much to follow a session with. """
	env = environment(config)
	found: dict[str, Row] = {}
	for file in (account_folder(env) / "sessions").glob("*.json"):
		# A session that ends takes its file away, and one that is removed its job
		with suppress(FileNotFoundError):
			process = kept(file, Process)
			# A crash leaves the file behind
			if process.job_id and psutil.pid_exists(process.pid):
				found[process.job_id] = Row(
					state="working" if process.status == "busy" else resting_state(process, env),
					session_id=process.session_id, name=process.name, status=process.status, since=process.status_updated_at,
				)
	return found


def resting_state(process: Process, env: Mapping[str, str]) -> str:
	""" The state the job of a background session tells while its process is not busy. An idle one is "blocked":
	its job goes on calling it "working" while it waits for its first prompt, and once its turn was interrupted. """
	state = str(kept(job_file(process.job_id, env), dict[str, object])["state"])
	return "blocked" if state == "working" and process.status == "idle" else state


def jobs(config: Path | None = None) -> dict[str, Job]:
	""" Every background session the account of `config` keeps, by id. """
	found: dict[str, Job] = {}
	for file in (account_folder(environment(config)) / "jobs").glob("*/state.json"):
		with suppress(FileNotFoundError):
			found[file.parent.name] = kept(file, Job)
	return found


def row_of(child_id: str, config: Path | None) -> Row:
	""" The row of a background session, a "done" one when the account of `config` lists it no more. """
	return live(config).get(child_id) or sessions(config).get(child_id) or Row(state="done")


def awake(row: Row) -> bool:
	""" Whether a background session works now, or waits for a permission in the middle of its turn.
	One whose turn was interrupted is still told "working", by an idle process.

	>>> awake(Row(state="working", status="busy")), awake(Row(state="blocked", status="waiting"))
	(True, True)
	>>> awake(Row(state="blocked", status="idle")), awake(Row(state="blocked")), awake(Row(state="done"))
	(False, False, False)
	>>> awake(Row(state="working", status="idle"))
	False
	"""
	return (row.state == "working" and row.status != "idle") or (row.state == "blocked" and row.status == "waiting")


def account_folder(env: Mapping[str, str]) -> Path:
	return Path(env.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")


def job_file(child_id: str, env: Mapping[str, str]) -> Path:
	""" Where the daemon of the account of `env` keeps a background session, `respawnFlags` among it:
	the options `claude respawn` starts it with again. """
	return account_folder(env) / "jobs" / child_id / "state.json"


@stp.retry(exceptions=(PermissionError, msgspec.DecodeError), max_attempts=5, delay=0.05)
def kept[T](file: Path, shape: type[T]) -> T:
	""" What Claude Code keeps in a file, read again when Windows refuses it or it is cut short, as while it is written. """
	return msgspec.json.decode(file.read_text(encoding="utf-8"), type=shape)


def flags_of(child_id: str, env: Mapping[str, str]) -> list[str]:
	""" The options a child runs with, those picked inside it among them, empty when this account keeps no job of it. """
	file = job_file(child_id, env)
	return msgspec.convert(kept(file, dict[str, object])["respawnFlags"], list[str]) if file.exists() else []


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


def change_flags(child_id: str, env: Mapping[str, str], choice: Choice, settings: Mapping[str, object]) -> None:
	""" Writes what a child runs with next into the options `claude respawn` gives it, as a running one reads none again.
	What the choice leaves empty stays, and so does the exact model of a family the child already runs. """
	file = job_file(child_id, env)
	job = kept(file, dict[str, object])
	window = {"autoCompactWindow": choice.autocompact} if choice.autocompact else {}
	flags = with_settings(flags_of(child_id, env), {**settings, **window})
	if choice.model and choice.model != choice_of(flags).model:
		flags = with_option(flags, "--model", choice.model)
	if choice.effort:
		flags = with_option(flags, "--effort", choice.effort)

	with stp.super_open(file, "w") as stream:
		stream.write(json.dumps(job | {"respawnFlags": flags}))


def with_settings(flags: list[str], settings: Mapping[str, object]) -> list[str]:
	""" The options with these settings added to the `--settings` they hold, whose hooks of the other events stay.

	>>> flags = with_settings(["--settings", '{"hooks": {"Stop": []}, "model": "opus"}'], {"hooks": {"PreToolUse": []}})
	>>> flags[1]
	'{"hooks": {"Stop": [], "PreToolUse": []}, "model": "opus"}'
	"""
	given = flags[flags.index("--settings") + 1] if "--settings" in flags else "{}"
	# The user may have named a file in place of the settings
	own = json.loads(given if given.lstrip().startswith("{") else Path(given).read_text(encoding="utf-8"))
	merged = {**own, **settings}
	if "hooks" in own and "hooks" in settings:
		merged["hooks"] = own["hooks"] | settings["hooks"]
	return with_option(flags, "--settings", json.dumps(merged))


def with_option(flags: list[str], option: str, value: str) -> list[str]:
	""" The options with this one given the value, in place of the one it had.

	>>> with_option(["--effort", "low", "-n", "Tests"], "--effort", "max"), with_option([], "--effort", "max")
	(['--effort', 'max', '-n', 'Tests'], ['--effort', 'max'])
	"""
	if option not in flags:
		return [*flags, option, value]
	at = flags.index(option) + 1
	return [*flags[:at], value, *flags[at + 1:]]


def dialog(child_id: str, config: Path | None) -> Dialog:
	""" The dialog a background session waits in, one that says nothing when it waits in none. """
	return kept(job_file(child_id, environment(config)), Dialog)


def broken_job(child_id: str, env: Mapping[str, str]) -> str | None:
	""" What the app reads of a background session's job that it does not have, None when it has it all. """
	file = job_file(child_id, env)
	job: dict[str, object] = kept(file, dict[str, object]) if file.exists() else {}
	missing = [key for key in JOB_KEYS if key not in job]
	return f"no {missing[0]} in {file}" if missing else None


def broken_rows(listed: list[JsonDict]) -> str | None:
	""" What the app reads of the list that a row does not have, None when they have it all. """
	for row in listed:
		wanted = ROW_KEYS + (BACKGROUND_KEYS if row.get("kind") == "background" else ())
		if missing := [key for key in wanted if key not in row]:
			return f"a {row.get('kind')} row has no {missing[0]}"
	return None

