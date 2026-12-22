""" The formats the hub, its runners and its clients exchange, kept in a snapshot so that a change of format shows in review. """
# Imports
import json
import os
import re
from pathlib import Path

import msgspec
from stouputils.typing import JsonDict

from clairechan.claude_code import ADVISORS, EFFORTS, MODELS
from clairechan.hub import from_client, to_client
from clairechan.hub_protocol import PROTOCOL, to_hub, to_runner

# Constants
SNAPSHOT: Path = Path(__file__).with_name("protocol_schema.json")
""" The JSON schema of each union of messages, which `CLAIRECHAN_SNAPSHOT=1` writes again after a deliberate change. """
DECLARATIONS: Path = Path(__file__).parent.parent / "tools" / "pwa" / "protocol.d.ts"
""" The TypeScript declarations of the messages the page exchanges with the hub, which `tsc` checks the page against. """
SCALARS: dict[str, str] = {"string": "string", "integer": "number", "number": "number", "boolean": "boolean", "null": "null"}
KNOWN: set[str] = {
	"type", "enum", "$ref", "items", "properties", "required", "additionalProperties", "anyOf",
	"discriminator", "description", "title", "default", "prefixItems", "minItems", "maxItems",
}
STATE: Path = Path(__file__).parent.parent / "src" / "clairechan" / "hub" / "static" / "js" / "state.js"


# Functions
def anything(_type: type) -> dict[str, object]:
	""" The schema of an `object` field, which takes any JSON value: msgspec refuses an empty one. """
	return {"description": "Any JSON value."}


def ts_type(schema: JsonDict) -> str:
	""" The TypeScript type of a schema, which fails on a construct the declarations do not know yet. """
	kind = schema.get("type")
	if schema.keys() - KNOWN:
		raise ValueError(f"Unknown keys in the schema {schema}")
	if "$ref" in schema:
		return schema["$ref"].removeprefix("#/$defs/")
	if "anyOf" in schema:
		return " | ".join(ts_type(option) for option in schema["anyOf"])
	if "enum" in schema:
		return " | ".join(json.dumps(value) for value in schema["enum"])
	if kind in SCALARS:
		return SCALARS[kind]
	if "prefixItems" in schema:
		return f"[{', '.join(ts_type(item) for item in schema['prefixItems'])}]"
	if kind == "array":
		item = ts_type(schema["items"])
		return f"({item})[]" if " | " in item else f"{item}[]"
	if kind == "object" and "additionalProperties" in schema:
		return f"{{ [key: string]: {ts_type(schema['additionalProperties'])} }}"
	if kind is None and schema.keys() == {"description"}:
		return "any"
	raise ValueError(f"Unknown construct in the schema {schema}")


def namespace(name: str, union: object) -> list[str]:
	""" The declarations of the messages of a union, as a namespace of interfaces and the `Message` type that joins them. """
	schemas, components = msgspec.json.schema_components([union], schema_hook=anything)
	lines = [f"\tnamespace {name} {{"]
	for component, schema in sorted(components.items()):
		if schema["type"] != "object" or "additionalProperties" in schema:
			raise ValueError(f"The component {component} is not an object with properties")
		lines += [f"\t\t/** {' '.join(schema['description'].split())} */"] if "description" in schema else []
		lines.append(f"\t\tinterface {component} {{")
		for key, prop in schema["properties"].items():
			lines.append(f"\t\t\t{key}{'' if key in schema['required'] else '?'}: {ts_type(prop)};")
		lines.append("\t\t}")
	return [*lines, f"\t\ttype Message = {ts_type(schemas[0])};", "\t}"]


def declarations() -> str:
	""" The TypeScript declarations of what the hub sends a client and what a client sends the hub. """
	header = (
		"// Written by tests/test_protocol_schema.py from the hub's messages: "
		"`CLAIRECHAN_SNAPSHOT=1 uv run pytest tests/test_protocol_schema.py` writes it again."
	)
	body = [*namespace("ToClient", to_client.Message), *namespace("FromClient", from_client.Message)]
	return "\n".join([header, "", "declare namespace Protocol {", *body, "}"]) + "\n"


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


def test_the_declarations_of_the_page_follow_the_messages_of_the_hub() -> None:
	if os.environ.get("CLAIRECHAN_SNAPSHOT"):
		DECLARATIONS.write_text(declarations(), encoding="utf-8", newline="\n")
		return
	assert DECLARATIONS.read_text(encoding="utf-8") == declarations(), (
		"The messages of the hub changed, so the types of the page did. Write the declarations again and commit them with the change: "
		"`CLAIRECHAN_SNAPSHOT=1 uv run pytest tests/test_protocol_schema.py`."
	)


def test_the_page_offers_the_models_and_efforts_of_claude_code() -> None:
	path = STATE.with_name("models.js")
	labels = {level: f"effort{level.title()}" for level in EFFORTS}
	script = (
		"// Generated by tests/test_protocol_schema.py with CLAIRECHAN_SNAPSHOT=1.\n"
		f"export const MODELS = {json.dumps(MODELS)};\n"
		f"export const ADVISORS = {json.dumps(ADVISORS)};\n"
		f"export const EFFORTS = {json.dumps(labels)};\n"
	)
	if os.environ.get("CLAIRECHAN_SNAPSHOT"):
		path.write_text(script, encoding="utf-8", newline="\n")
	assert path.read_text(encoding="utf-8") == script


def test_the_page_speaks_the_version_of_the_hub() -> None:
	assert re.search(rf"^export const PROTOCOL = {PROTOCOL};$", STATE.read_text(encoding="utf-8"), re.MULTILINE)

