""" The rollout file of a Codex thread, which alone counts compaction and identifies repeated responses. """
# Imports
import json
import os
from pathlib import Path

from clairechan.codex.protocol import Tokens
from clairechan.conversations.permission import mask_text


# Functions
def activity(path: Path, offset: int | None, turn: str) -> tuple[int | None, list[str | Tokens]]:
	""" Calls and per-response usage written since `offset`, with where the next read goes on from.
	A None offset starts at the end so that resuming a thread never publishes its history. """
	items: list[str | Tokens] = []
	try:
		with path.open("rb") as file:
			if offset is None:
				return file.seek(0, os.SEEK_END), []
			file.seek(offset)
			for line in file:
				if not line.endswith(b"\n"):
					break
				offset += len(line)
				if not any(tag in line for tag in (b'"custom_tool_call"', b'"function_call"', b'"token_usage_record"')):
					continue
				match json.loads(line):
					case {"type": "token_usage_record", "payload": {
						"turn_id": current, "response_id": str(response), "usage": {
							"input_tokens": int(read), "cached_input_tokens": int(cached), "output_tokens": int(written),
						},
					}} if current == turn:
						items.append(Tokens(read, cached, written, response))
					case {"type": "response_item", "payload": {"type": "custom_tool_call", "name": "exec", "input": str(code)}}:
						items.append(mask_text(code))
					case {"type": "response_item", "payload": {
						"type": "function_call", "name": "exec_command", "arguments": str(args),
					}}:
						items.append(mask_text(args))
					case _:
						pass
	except FileNotFoundError:
		return offset or 0, items
	except (OSError, ValueError):
		pass
	return offset, items

