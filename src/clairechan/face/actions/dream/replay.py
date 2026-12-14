""" Judges a memory by replaying the error it should prevent on a fresh session, once without the memory and once with it. """
# Imports
import json
import re
import tempfile
from pathlib import Path

import msgspec

from clairechan.claude_code import PROBE_FLAGS, run
from clairechan.face.actions.dream.memory import HOME, REPO
from clairechan.i18n import tr

# Constants
REPLAYS: Path = HOME / "replays"
""" One TOML file per past error, as a `Case`. """
MAX_REPLAYS: int = 5
""" Cases replayed in a dream: each costs two sessions of `MODEL`. """
MODEL: str = "sonnet"
RUN_S: int = 300


# Classes
class Case(msgspec.Struct, frozen=True):
	""" A past error: the task that led a session to it, and what its output looks like. """
	memory: str
	""" The name of the memory that should prevent it. """
	task: str
	error: str
	""" A regex that matches the files the session wrote when it made the mistake. """
	files: dict[str, str] = {}
	""" The files the session starts from, by name. """


# Functions
def replay() -> str:
	""" Replays the first `MAX_REPLAYS` cases of `REPLAYS` and tells, for each memory, whether it prevented its error. """
	cases = [msgspec.toml.decode(path.read_bytes(), type=Case) for path in sorted(REPLAYS.glob("*.toml"))[:MAX_REPLAYS]]
	if not cases:
		return tr(f"No case in {REPLAYS}.", f"Aucun cas dans {REPLAYS}.")
	return "\n".join(f"{case.memory}: {verdict(case)}" for case in cases)


def verdict(case: Case) -> str:
	""" Whether the memory works, is ignored, or the error did not happen without it, so that nothing can be judged. """
	if not made_the_error(case, memory=False):
		return "not reproduced"
	return "ignored" if made_the_error(case, memory=True) else "works"


def made_the_error(case: Case, *, memory: bool) -> bool:
	""" Whether a fresh session, with its auto memory holding the memory file or nothing, writes what `case.error` matches. """
	with tempfile.TemporaryDirectory() as work, tempfile.TemporaryDirectory() as notes:
		folder = Path(work)
		for name, text in case.files.items():
			(folder / name).write_text(text, encoding="utf-8")
		held = (REPO / "memory" / f"{case.memory}.md").read_text(encoding="utf-8") if memory else ""
		(Path(notes) / "MEMORY.md").write_text(held, encoding="utf-8")
		settings = json.dumps({"autoMemoryDirectory": notes})
		run(
			"--print", case.task, "--model", MODEL, "--permission-mode", "acceptEdits", "--settings", settings,
			cwd=folder, timeout=RUN_S, creationflags=PROBE_FLAGS,
		)
		texts = [path.read_text(encoding="utf-8", errors="replace") for path in folder.rglob("*") if path.is_file()]
		return any(re.search(case.error, text, re.MULTILINE) for text in texts if text not in case.files.values())

