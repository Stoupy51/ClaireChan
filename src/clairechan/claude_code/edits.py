""" What a tool call of Claude Code changes in the files it writes, counted from its input as its diff shows it. """
# Imports
import difflib
from collections.abc import Mapping

import msgspec


# Classes
class Replacement(msgspec.Struct, frozen=True):
	""" A text an `Edit` call, or each of the `edits` of a `MultiEdit` one, replaces in a file. """
	old_string: str = ""
	new_string: str = ""


# Functions
def lines_changed(tool: str, tool_input: Mapping[str, object]) -> tuple[int, int]:
	""" The lines a tool call adds to and removes from a file, both 0 for a tool that writes none.
	A `Write` counts every line it writes as added, whatever the file held before.

	>>> lines_changed("Edit", {"file_path": "a.py", "old_string": "a\\nb\\nc", "new_string": "a\\nB\\nc\\nd"})
	(2, 1)
	>>> lines_changed("Write", {"file_path": "a.py", "content": "a\\nb\\n"}), lines_changed("Read", {"file_path": "a.py"})
	((2, 0), (0, 0))
	"""
	if tool == "Write":
		return len(str(tool_input.get("content", "")).splitlines()), 0
	replaced = msgspec.convert(tool_input.get("edits", [tool_input]), list[Replacement]) if tool in ("Edit", "MultiEdit") else []
	changes = [
		change for replacement in replaced
		for change in difflib.SequenceMatcher(
			None, replacement.old_string.splitlines(), replacement.new_string.splitlines(), autojunk=False,
		).get_opcodes()
		if change[0] != "equal"
	]
	return sum(end - start for *_, start, end in changes), sum(end - start for _, start, end, *_ in changes)

