""" What the thinking blocks of Claude hold: the notes it writes to the user before a tool call, and its own reasoning,
whose text is empty unless Claude Code runs with the setting `showThinkingSummaries`. """
# Imports
import base64
from dataclasses import dataclass


# Classes
@dataclass(frozen=True)
class Thought:
	""" A summary of the model's reasoning, which is never told as something it said. """
	text: str


# Functions
def is_note(display: str, signature: str) -> bool:
	""" Whether a thinking block of a transcript that has a text is a note to the user.

	Args:
		display: The `thinkingDisplay` of its entry: `updates` gives a text to the notes alone, `summarized` to the reasoning too.
		signature: The signature of the block, which opens on its kind.

	>>> is_note("updates", "")
	True
	>>> is_note("summarized", base64.b64encode(b"\\x12\\x11B\\tnarration").decode())
	True
	>>> is_note("summarized", base64.b64encode(b"\\x12\\x10B\\x08thinking").decode())
	False
	"""
	return display == "updates" or b"narration" in base64.b64decode(signature[:64])

