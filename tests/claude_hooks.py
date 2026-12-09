""" The hooks of Claude Code as the tests post them: the payload it sends, and the event the app decodes from it. """
# Imports
import json

from stouputils.typing import JsonDict

from clairechan.claude_code import hooks


# Functions
def payload(name: str, **fields: object) -> JsonDict:
	""" What Claude Code posts for the event `name`, with the fields every event has unless `fields` gives them. """
	return {"hook_event_name": name, "session_id": "s1", "transcript_path": "", "cwd": "", **fields}


def body(name: str, **fields: object) -> bytes:
	return json.dumps(payload(name, **fields)).encode()


def event(name: str, **fields: object) -> hooks.Event:
	return hooks.decode(body(name, **fields))

