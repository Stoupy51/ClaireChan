""" What crosses each boundary of the app while a test runs, as shapes: a refactor changes none of them, and a change of format
shows in the diff of `tests/recordings/`, which its author writes again on purpose with `CLAIRECHAN_SNAPSHOT=1`. """
# Imports
import json
import os
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from stouputils.typing import JsonDict, is_generic_instance

# Constants
SNAPSHOT: bool = bool(os.environ.get("CLAIRECHAN_SNAPSHOT"))
RECORDINGS: Path = Path(__file__).with_name("recordings")
RUNNER_TO_HUB: str = "hub runner>hub"
""" The boundary of what a runner, or the core as one, sends the hub, which the tests that fake the hub's socket record too. """
DATA_KEY: re.Pattern[str] = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-.*|\d+|.*[\\/:.@ ].*|[0-9a-f]{16,}")
""" A key that is data rather than a field: a uuid, a number, a path, a name with a dot, a long hash. """
DATA_MAPS: frozenset[str] = frozenset({
	"answers", "arguments", "children", "glossary", "hook_payloads", "machines", "mcp_servers", "offsets", "read", "servers", "sizes",
	"stream_lines",
})
""" The maps, by the field holding them (or the file for a root one), whose keys are always data: questions, ids, terms, names. """
STATE_FILES: frozenset[str] = frozenset({
	"alarms", "appearance", "children", "conversations", "copy", "dream", "hook_payloads", "matrix", "mcp_servers", "stream_lines",
})
""" The JSON files the app keeps its state in, the ones of the tests' inputs left out. """


# Functions
def shape(value: object, field: str = "") -> str:
	""" What a JSON value is made of, without its values, a key that is data standing for all of them.

	>>> shape({"b": 1, "a": [True, None, "x", 2.5]})
	'{a: [bool, null, number, str], b: number}'
	>>> shape({"7": "x", "8": "y", "9": 3})
	'{*: number | str}'
	>>> shape({"answers": {"Which?": "x"}})
	'{answers: {*: str}}'
	"""
	if isinstance(value, bool):
		return "bool"
	if isinstance(value, int | float):
		return "number"
	if value is None:
		return "null"
	if is_generic_instance(value, dict[str, object]):
		fields: dict[str, set[str]] = {}
		for key, item in value.items():
			name = "*" if field in DATA_MAPS or DATA_KEY.fullmatch(key) else key
			fields.setdefault(name, set()).add(shape(item, key))
		return "{" + ", ".join(f"{key}: {' | '.join(sorted(shapes))}" for key, shapes in sorted(fields.items())) + "}"
	if is_generic_instance(value, list[object]):
		return "[" + ", ".join(sorted({shape(item, field) for item in value})) + "]"
	return "str"


class Recorder:
	""" The shapes seen by one test, as lines of `<boundary>: <shape>`. """

	def __init__(self) -> None:
		self.seen: set[str] = set()
		self.module: str = ""
		self.test: str = ""

	def note(self, boundary: str, message: object, field: str = "") -> None:
		""" A message goes under its kind, and under the kind of the event it holds when it has one: names rather than values. """
		shown = shape(message, field)
		fields: dict[str, object] = message if is_generic_instance(message, dict[str, object]) else {}
		event = fields.get("event")
		step: dict[str, object] = event if is_generic_instance(event, dict[str, object]) else {}
		if isinstance(kind := fields.get("kind"), str):
			boundary += f" {kind}" + (f"/{name}" if isinstance(name := step.get("kind"), str) else "")
		self.seen.add(f"{boundary}: {shown}")

	def wire(self, boundary: str, text: str | bytes | None) -> None:
		""" A message of a WebSocket: JSON in a text frame, anything else only told apart. """
		if isinstance(text, str):
			try:
				self.note(boundary, json.loads(text))
			except ValueError:
				self.note(boundary, "text")
		elif text is not None:
			self.note(boundary, "bytes")

	def files(self, root: Path) -> None:
		""" The state files and the hub's database a test left under its folder. """
		for path in sorted(root.rglob("*.json")):
			if path.stem in STATE_FILES:
				self.note(f"file {path.stem}", json.loads(path.read_text(encoding="utf-8")), path.stem)
			elif path.parent.name == "sessions":
				self.note("file sessions/*", json.loads(path.read_text(encoding="utf-8")))
		if (database := root / "hub.db").exists():
			with closing(sqlite3.connect(f"file:{database.as_posix()}?mode=ro", uri=True)) as db:
				for kind, name, sql in db.execute("SELECT type, name, sql FROM sqlite_master WHERE sql IS NOT NULL ORDER BY name"):
					self.seen.add(f"sqlite {kind} {name}: {' '.join(sql.split())}")
				self.seen.add(f"sqlite user_version: {db.execute('PRAGMA user_version').fetchone()[0]}")

	def lines(self) -> list[str]:
		""" What the test recorded, sorted as its module's recording keeps it. """
		return sorted(self.seen)


RECORDER: Recorder = Recorder()
""" The one recording of the test running, which the fakes of a WebSocket tell what they are sent. """


def recorded(module: str) -> JsonDict:
	""" The recording of a module's tests, by test, empty before its first snapshot. """
	path = RECORDINGS / f"{module}.json"
	return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def check(module: str, test: str, lines: list[str]) -> None:
	""" Fails on a shape the recording of the test's module does not hold, or writes the recording again.

	A shape it holds and the test did not send passes:
	a message sent after a reply, such as what fills the context, may come after the test ended on a slow machine.
	A changed field or a new kind of message is a shape it does not hold. """
	known = recorded(module)
	if SNAPSHOT:
		if lines:
			known[test] = lines
		else:
			known.pop(test, None)
		path = RECORDINGS / f"{module}.json"
		if known:
			RECORDINGS.mkdir(exist_ok=True)
			path.write_text(json.dumps(known, indent="\t", sort_keys=True) + "\n", encoding="utf-8", newline="\n")
		else:
			path.unlink(missing_ok=True)
		return
	expected = set(known.get(test, []))
	assert not (unknown := sorted(set(lines) - expected)), (
		f"What {test} sends over a boundary changed: if it is deliberate, write the recording again with "
		f"`CLAIRECHAN_SNAPSHOT=1 uv run pytest tests/{module}.py`.\n"
		f"Not recorded: {unknown}\nRecorded and not sent this time: {sorted(expected - set(lines))}"
	)

