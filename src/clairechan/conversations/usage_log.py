""" The log of what each background agent used, written by her face when an agent stops, read by the face for her spoken reports
and by the core for the hub. """
# Imports
import json
from datetime import datetime
from pathlib import Path

import msgspec
from stouputils.typing import JsonDict

from clairechan.claude_code import transcripts
from clairechan.paths import APP_DATA

# Constants
USAGE_LOG: Path = APP_DATA / "usage.jsonl"
""" One line per time an agent stopped, holding what it used since it started: the last line of an agent is its total. """
KINDS: tuple[str, ...] = (*transcripts.CONTEXT_KINDS, "output_tokens")
""" The token counts of a line of the log. """


# Classes
class Agent(msgspec.Struct, frozen=True):
	""" What a background agent used, as the hub is told it, its time in seconds since 1970. """
	agent: str
	session: str
	description: str
	model: str
	turns: int
	peak_context: int
	input: int
	output: int
	cache_read: int
	cache_write: int
	at: float


# Functions
def append(log: Path, row: dict[str, object]) -> None:
	with log.open("a", encoding="utf-8") as file:
		file.write(json.dumps({"time": datetime.now().isoformat(timespec="seconds"), **row}) + "\n")


def last_lines(log: Path | None = None) -> list[JsonDict]:
	""" The last line of each agent of the log, `USAGE_LOG` by default, which holds what it used in all. """
	log = log or USAGE_LOG
	if not log.exists():
		return []
	return list({row["agent"]: row for row in map(json.loads, log.read_text(encoding="utf-8").splitlines())}.values())


def for_hub(log: Path | None = None) -> list[Agent]:
	return [
		Agent(
			agent=row["agent"], session=row.get("session", ""), description=row["description"], model=row["model"],
			turns=row["turns"], peak_context=row["peak_context"], input=row["input_tokens"], output=row["output_tokens"],
			cache_read=row["cache_read_input_tokens"], cache_write=row["cache_creation_input_tokens"],
			at=datetime.fromisoformat(row["time"]).timestamp(),
		)
		for row in last_lines(log)
	]

