""" The formats the hub, its runners and its clients exchange, kept in a snapshot so that a change of format shows in review. """
# Imports
import json
import os
import re
from pathlib import Path

import msgspec

from clairechan.hub import from_client, to_client
from clairechan.hub_protocol import PROTOCOL, to_hub, to_runner

# Constants
SNAPSHOT: Path = Path(__file__).with_name("protocol_schema.json")
""" The JSON schema of each union of messages, which `CLAIRECHAN_SNAPSHOT=1` writes again after a deliberate change. """
STATE: Path = Path(__file__).parent.parent / "src" / "clairechan" / "hub" / "static" / "js" / "state.js"


# Functions
def anything(_type: type) -> dict[str, object]:
	""" The schema of an `object` field, which takes any JSON value: msgspec refuses an empty one. """
	return {"description": "Any JSON value."}


def current() -> str:
	""" The schema of what the hub sends a runner, a runner sends the hub, a client sends the hub and the hub sends a client. """
	unions: dict[str, object] = {
		"to_runner": to_runner.Message, "to_hub": to_hub.Frame, "from_client": from_client.Message, "to_client": to_client.Message,
	}
	schemas = {name: msgspec.json.schema_components([union], schema_hook=anything) for name, union in unions.items()}
	described = {name: {"schema": found[0][0], "components": found[1]} for name, found in schemas.items()}
	return json.dumps({"protocol": PROTOCOL, **described}, indent="\t", sort_keys=True) + "\n"


def test_a_change_of_format_of_what_the_hub_exchanges_shows_in_the_snapshot() -> None:
	if os.environ.get("CLAIRECHAN_SNAPSHOT"):
		SNAPSHOT.write_text(current(), encoding="utf-8", newline="\n")
		return
	assert SNAPSHOT.read_text(encoding="utf-8") == current(), (
		"The format of what the hub exchanges changed. When an older runner or page cannot read it any more, raise PROTOCOL in "
		"hub_protocol/__init__.py and in hub/static/js/state.js. Then write the snapshot again and commit it with the change: "
		"`CLAIRECHAN_SNAPSHOT=1 uv run pytest tests/test_protocol_schema.py`."
	)


def test_the_page_speaks_the_version_of_the_hub() -> None:
	assert re.search(rf"^export const PROTOCOL = {PROTOCOL};$", STATE.read_text(encoding="utf-8"), re.MULTILINE)

