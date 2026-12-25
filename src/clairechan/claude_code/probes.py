""" One probe per surface of Claude Code the app reads, run when `claude --version` changes, naming what broke. """
# Imports
import shutil
import subprocess
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from clairechan.claude_code import (
	HOME,
	PROBE_FLAGS,
	PROJECTS,
	background,
	catalog,
	environment,
	hooks,
	panels,
	run,
	stream,
	task_list,
	transcripts,
	trust,
	usage,
)
from clairechan.claude_code.terminal import FLAGS as TERMINAL_FLAGS
from clairechan.paths import APP_DATA

# Constants
VERSION_FILE: Path = APP_DATA / "claude_version"
""" The version of Claude Code the probes last ran on. """
RESUME_WAIT_S: int = 120
""" How long a copied session may take to resume and tell its context, which a long one reads whole first. """


# Classes
@dataclass(frozen=True)
class Update:
	version: str
	broken: dict[str, str]
	""" Why each surface that fails is broken, by the surface's name. """


# Functions
def after_update() -> Update | None:
	""" Runs every probe when Claude Code has a version the probes did not run on yet, None when it has not changed. """
	version = run("--version", creationflags=PROBE_FLAGS).stdout.strip()
	if VERSION_FILE.exists() and VERSION_FILE.read_text(encoding="utf-8") == version:
		return None
	broken: dict[str, str] = {}
	for surface, probe in PROBES.items():
		try:
			problem = probe()
		except Exception as error:  # noqa: BLE001 # a probe fails however Claude Code changed
			problem = f"{type(error).__name__}: {error}"
		if problem:
			broken[surface] = problem
	VERSION_FILE.write_text(version, encoding="utf-8")
	return Update(version, broken)


def probe_usage() -> str | None:
	return None if panels.plan_usage(PROBE_FLAGS) else "get_usage does not tell the two limits"


def probe_context() -> str | None:
	if not (newest := newest_transcript()):
		return None
	shown = panels.context(newest.stem, PROBE_FLAGS)
	return None if shown else "the /context panel does not show the model, the size and the table"


def probe_stream() -> str | None:
	help_text = run("--help", creationflags=PROBE_FLAGS).stdout
	if missing := stream.missing_flags(help_text):
		return f"--help does not list {', '.join(missing)}"
	return stream.broken_lines()


def probe_terminal() -> str | None:
	help_text = run("--help", creationflags=PROBE_FLAGS).stdout
	return f"--help does not list {', '.join(missing)}" if (missing := stream.missing_flags(help_text, TERMINAL_FLAGS)) else None


def probe_background() -> str | None:
	help_text = run("--help", creationflags=PROBE_FLAGS).stdout
	if missing := stream.missing_flags(help_text, background.FLAGS):
		return f"--help does not list {', '.join(missing)}"
	if background.ATTACH_HELP not in run(*background.ATTACH[1:], "--help", creationflags=PROBE_FLAGS).stdout:
		return "claude attach is gone"
	if background.RESPAWN_HELP not in run("respawn", "--help", creationflags=PROBE_FLAGS).stdout:
		return "claude respawn is gone"
	if background.ALL_HELP not in run("agents", "--help", creationflags=PROBE_FLAGS).stdout:
		return "claude agents --all is gone"

	# Raises when the file of a running session changed
	background.live()
	listed = background.rows(PROBE_FLAGS)
	child_id = next((row["id"] for row in listed if row["kind"] == "background"), "")
	return background.broken_rows(listed) or (background.broken_job(child_id, environment()) if child_id else None)


def probe_transcripts() -> str | None:
	newest = newest_transcript()
	return transcripts.broken_rows(list(transcripts.read_rows(newest))) if newest else None


def probe_resume_elsewhere() -> str | None:
	""" Whether a session copied from another machine resumes here.
	The newest transcript is copied under another id into the project of another folder.
	It is resumed by its id from her own folder and asked what fills its context, which takes no model call. """
	newest = newest_transcript()
	if newest is None:
		return None
	session = str(uuid.uuid4())
	project = PROJECTS / transcripts.project_name(f"/elsewhere/{session}")
	project.mkdir(parents=True)
	try:
		shutil.copyfile(newest, project / f"{session}.jsonl")
		told = measure_copy(session)
	finally:
		shutil.rmtree(project, ignore_errors=True)
	lines = [line for line in told.splitlines() if line.startswith("{")]
	measured = [event for line in lines for event in stream.read(line) if isinstance(event, usage.Measured)]
	return None if measured else "a transcript copied into another project does not resume by its id"


def newest_transcript() -> Path | None:
	""" The default login's, the one the probes run on: the conversation she is in may belong to another account. """
	return max(PROJECTS.glob("*/*.jsonl"), key=lambda path: path.stat().st_mtime, default=None)


def measure_copy(session: str) -> str:
	""" What a session resumed from her folder, by its id, without keeping anything, writes once asked what fills its context. """
	done = subprocess.run(
		["claude", *stream.OPTIONS, "--resume", session, "--fork-session", "--no-session-persistence"],
		input=usage.measure("probe"), cwd=HOME, env=environment(), capture_output=True, text=True, encoding="utf-8",
		errors="replace", timeout=RESUME_WAIT_S, creationflags=PROBE_FLAGS, check=False,
	)
	return done.stdout


def probe_models() -> str | None:
	return None if catalog.refresh() else "initialize does not list the models"


def probe_config() -> str | None:
	return trust.broken_file(trust.read())


def probe_hooks() -> str | None:
	return hooks.broken_payloads()


def probe_task_list() -> str | None:
	return task_list.broken_files(PROJECTS.parent)


PROBES: dict[str, Callable[[], str | None]] = {
	"usage": probe_usage, "context": probe_context, "stream": probe_stream, "terminal": probe_terminal,
	"background": probe_background, "transcripts": probe_transcripts,
	"resume_elsewhere": probe_resume_elsewhere, "config": probe_config, "hooks": probe_hooks, "models": probe_models,
	"task_list": probe_task_list,
}
""" What each surface's probe returns: why it is broken, None when it works. """

