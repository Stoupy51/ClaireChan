""" What the hub is told of a sister session while it works, read from its transcript. """
# Imports
import json

import msgspec

from clairechan.claude_code import stream, transcripts
from clairechan.conversations import accounts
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
		self.progress = transcripts.Progress()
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
		events = [
			event for row in rows for event in [
				*self.progress.steps([row]),
				*(
					msgspec.to_builtins(outcome_of(result)) for result in stream.read(json.dumps(row))
					if isinstance(result, stream.Result)
				),
			]
		] + (self.progress.end() if state != "running" else [])
		if not events and before == (self.session, self.cwd, self.state):
			return None
		shown = [
			msgspec.to_builtins(tool_of(event["tool"], event["input"], event["use"])) if event["kind"] == "tool" else event
			for event in events
		]
		told = to_core.Child(
			id=self.child_id, name=self.name, state=state, session=self.session, cwd=self.cwd, start=self.sent, events=shown,
		)
		self.sent += len(events)
		return told

