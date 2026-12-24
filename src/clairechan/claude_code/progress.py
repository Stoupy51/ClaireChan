""" The steps of a session's work, read from the entries of its transcript as it grows. """
# Imports
import re
from collections.abc import Iterable
from dataclasses import dataclass

import msgspec

from clairechan.claude_code import COMPACTED
from clairechan.claude_code.stream import Said, Used
from clairechan.claude_code.transcripts import prompt_in, texts_of

# Constants
COMPACT: re.Pattern[str] = re.compile(r"<command-name>/compact</command-name>(?:.*<command-args>(.*)</command-args>)?", re.DOTALL)
""" A `/compact` asked for, with what to keep of the conversation, which Claude Code writes once it is compacted. """


# Classes
class Block(msgspec.Struct, frozen=True):
	""" A block of a message of the model: a text, a tool call, or its thinking, which is left out. """
	type: str
	text: str = ""
	name: str = ""
	input: dict[str, object] = {}
	id: str = ""


class Message(msgspec.Struct, frozen=True):
	content: list[Block]


@dataclass(frozen=True)
class Prompt:
	""" A prompt of the user, or of another session as the block that holds it. """
	text: str


@dataclass(frozen=True)
class Reply:
	""" The last text of a turn that is over. """
	text: str


type Step = Prompt | Said | Used | Reply


class Progress:
	""" A session's work as it goes, turned from its transcript's entries into steps: the prompts of the user and of other sessions,
	every text of the model, every tool it called, and once a turn is over its last text.
	Tool results, agents and slash commands but `/compact` are left out.

	>>> progress = Progress()
	>>> user = {"type": "user", "message": {"content": "Lance les tests."}}
	>>> blocks = [{"type": "text", "text": "Je lance."}, {"type": "tool_use", "name": "Bash"}]
	>>> progress.steps([user, {"type": "assistant", "message": {"content": blocks}}])
	[Prompt(text='Lance les tests.'), Said(text='Je lance.'), Used(tool='Bash', input={}, id='')]
	>>> queued = {"type": "queued_command", "prompt": "Et le lint.", "origin": {"kind": "human"}}
	>>> progress.steps([{"type": "attachment", "attachment": queued}])
	[Prompt(text='Et le lint.')]
	>>> progress.end(), progress.end()
	([Reply(text='Je lance.')], [])
	"""

	def __init__(self) -> None:
		self.last = ""
		""" The last text of the turn running, which becomes its reply once the turn is over. """

	def steps(self, rows: Iterable[dict[str, object]]) -> list[Step]:
		""" The steps of new entries of the transcript, a prompt ending the turn before it unless that turn took it in. """
		found: list[Step] = []
		for row in rows:
			if prompt := prompt_in(row):
				found += [*([] if "attachment" in row else self.end()), Prompt(prompt)]
			elif row.get("type") == "user" and (compact := COMPACT.match(" ".join(texts_of(row)))):
				found += [*self.end(), Prompt(f"/compact {compact[1] or ''}".strip())]
				self.last = COMPACTED
			elif row.get("type") == "assistant" and not (row.get("isSidechain") or row.get("isMeta")):
				found += [step for block in msgspec.convert(row["message"], Message).content if (step := self.step(block))]
		return found

	def step(self, block: Block) -> Step | None:
		if block.type == "tool_use":
			return Used(block.name, block.input, block.id)
		if block.type == "text" and (text := block.text.strip()):
			self.last = text
			return Said(text)
		return None

	def end(self) -> list[Step]:
		""" The reply of the turn running, once it is over, nothing when it said nothing. """
		reply, self.last = self.last, ""
		return [Reply(reply)] if reply else []

