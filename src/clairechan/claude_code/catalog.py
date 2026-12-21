""" The version each model's alias resolves to, which Claude Code tells a session as it initializes, without a model call. """
# Imports
import json
import subprocess
from pathlib import Path

import msgspec
import stouputils as stp

from clairechan.claude_code import HOME, MODELS, PROBE_FLAGS, environment, stream
from clairechan.paths import APP_DATA

# Constants
FILE: Path = APP_DATA / "claude_models.json"
""" The versions last read, which her menu and the hub's page show without starting `claude`. """
ASKED: str = json.dumps({"type": "control_request", "request_id": "models", "request": {"subtype": "initialize"}}) + "\n"
COMMAND: tuple[str, ...] = (
	"claude", *stream.OPTIONS, "--no-session-persistence", "--strict-mcp-config", "--settings", '{"disableAllHooks": true}',
)
TIMEOUT_S: int = 60


# Classes
class Offered(msgspec.Struct, rename="camel"):
	""" A row of the models Claude Code offers, `value` being what `claude --model` takes. """
	value: str
	resolved_model: str = ""


class Listed(msgspec.Struct):
	models: list[Offered] = []


class Answer(msgspec.Struct):
	response: Listed


class Line(msgspec.Struct):
	type: str
	response: Answer | None = None


# Functions
def versions() -> dict[str, str]:
	""" The version of each alias of `MODELS` as last read, empty before the first read. """
	return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else {}


def refresh() -> dict[str, str]:
	""" Asks `claude` for its models and keeps their versions, empty when it does not tell them. """
	try:
		done = subprocess.run(
			COMMAND, input=ASKED, cwd=HOME, env=environment(), capture_output=True, text=True, encoding="utf-8",
			errors="replace", timeout=TIMEOUT_S, creationflags=PROBE_FLAGS, check=False,
		)
	except (OSError, subprocess.TimeoutExpired):
		return {}
	if found := read(done.stdout):
		stp.json_dump(found, FILE)
	return found


def read(output: str) -> dict[str, str]:
	""" The versions in what a session wrote once asked to initialize, none when the answer has another shape.

	>>> offered = [{"value": "opus", "resolvedModel": "claude-opus-5-6-20261201"}, {"value": "claude-opus-5-5"}]
	>>> answer = {"type": "control_response", "response": {"response": {"models": offered}}}
	>>> read('{"type": "system"}' + chr(10) + json.dumps(answer))
	{'opus': '5.6'}
	>>> read('{"type": "control_response", "response": {"subtype": "error"}}')
	{}
	"""
	try:
		lines = [msgspec.json.decode(line, type=Line) for line in output.splitlines() if '"control_response"' in line]
	except msgspec.DecodeError:
		return {}
	return {
		# A part of 8 digits is the date of a release
		offered.value: ".".join(part for part in offered.resolved_model.split("-")[2:] if len(part) < 3)
		for line in lines if line.type == "control_response" and line.response
		for offered in line.response.response.models
		if offered.value in MODELS and offered.resolved_model.startswith(f"claude-{offered.value}-")
	}

