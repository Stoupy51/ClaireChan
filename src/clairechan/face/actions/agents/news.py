""" What the hub is told of a sister session while it works, read from its transcript. """
# Imports
import json
from typing import assert_never

import msgspec

from clairechan.claude_code import stream, transcripts
from clairechan.claude_code.progress import Progress, Prompt, Reply, Step
from clairechan.conversations import accounts
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import outcome_of, tool_of
from clairechan.link import to_core


# Classes
class News:
	""" What the hub is told of a child, each time something changed: its `state` ("running", "done" or "failed"),
	and once its session is known, its folder and the `events` its transcript gained, `start` being how many came before. """

	def __init__(self, child_id: str, name: str) -> None:
		self.child_id, self.name = child_id, name
		self.session = self.cwd = self.state = ""
		self.tail: transcripts.Tail | None = None
		self.progress = Progress()
		self.sent = 0
		""" How many events the hub was told. """

	def of(self, session: str, state: str) -> to_core.Child | None:
		""" What changed since the last poll, None when nothing did. """
		before = (self.session, self.cwd, self.state)
		self.session, self.state = session or self.session, state
		if self.tail is None and self.session and (paths := accounts.Pool.load(accounts.FILE).transcripts(self.session)):
			self.tail = transcripts.Tail(paths[0], self.session)
		rows = self.tail.read() if self.tail else []
		self.cwd = self.cwd or transcripts.folder_of_session(rows)
		# Each entry's steps, then the outcomes of the tool calls it answers that failed or returned pictures
		steps = [
			step for row in rows for step in [
				*self.progress.steps([row]), *(each for each in stream.read(json.dumps(row)) if isinstance(each, stream.Result)),
			]
		] + (self.progress.end() if state != "running" else [])
		if not steps and before == (self.session, self.cwd, self.state):
			return None
		told = to_core.Child(
			id=self.child_id, name=self.name, state=state, session=self.session, cwd=self.cwd, start=self.sent,
			events=[msgspec.to_builtins(kept(step)) for step in steps],
		)
		self.sent += len(steps)
		return told


# Functions
def kept(step: Step | stream.Result) -> to_hub.Events:
	""" A step as the hub keeps it. """
	match step:
		case Prompt(text):
			return to_hub.Prompt(text=text)
		case stream.Said(text):
			return to_hub.Said(text=text)
		case stream.Used(tool, tool_input, use):
			return tool_of(tool, tool_input, use)
		case stream.Result():
			return outcome_of(step)
		case Reply(text):
			return to_hub.Reply(text=text)
		case _:
			assert_never(step)

