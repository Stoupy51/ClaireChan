""" What a machine sends the keeper of its conversations' copies: the pieces its transcripts gained, as `Rules` allow,
and what the keeper held of them, which the pieces go on from. """
# Imports
import base64
import logging
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path

import msgspec

from clairechan.claude_code import transcripts
from clairechan.conversations.copies import PIECE_BYTES, Rules
from clairechan.hub_protocol import to_hub, to_runner

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.copies")
SCAN_BYTES: int = 8 * 1024 * 1024
""" How much of a transcript is read at once to find its folders and the patterns of `Rules.private_tools`. """


# Classes
# Grows as the keeper reports sizes and as the transcript is scanned
@dataclass
class Sent:
	""" What a sender knows of a conversation's copy on the keeper. """
	sizes: dict[str, int] = field(default_factory=dict[str, int])
	""" The size the keeper holds of each file, by its path from the session's project folder. """
	scanned: int = 0
	""" How much of the session's transcript was read for its folders and patterns. """
	folders: set[str] = field(default_factory=set[str])
	refused: str = ""
	""" Why the conversation stays on this machine, empty while it may be copied. """


class Copier:
	""" Sends the keeper what the transcripts of the conversations this machine holds gained, as `Rules` allow. """

	def __init__(self, rules: Rules) -> None:
		self.rules = rules
		self.sent: dict[str, Sent] = {}
		self.known = threading.Event()
		""" Set once the keeper told the sizes it holds, before which nothing is sent: it would be sent again from the start. """

	def on_held(self, message: to_runner.Held) -> None:
		""" Takes the sizes the keeper holds, which the pieces go on from. """
		for conversation, sizes in message.held.items():
			self.state(conversation).sizes = dict(sizes)
		self.known.set()

	def on_copied(self, message: to_runner.Copied) -> None:
		""" Takes the size the keeper holds of a file whose piece did not follow it. """
		self.state(message.conversation).sizes[message.file] = message.size

	def lost(self) -> None:
		""" The keeper went away: what it holds is told again when it is back. """
		self.known.clear()
		# The thread that sends the pieces may add a conversation meanwhile
		for sent in list(self.sent.values()):
			sent.sizes = {}

	def state(self, conversation: str) -> Sent:
		return self.sent.setdefault(conversation, Sent())

	def pieces(self, conversation: str, transcript: Path, cwd: str = "") -> Iterator[to_runner.Copy | to_hub.Uncopy]:
		""" The messages that bring the keeper's copy of a conversation up to its session's files, `uncopy` alone once the rules
		keep it here. Each piece counts as held once given: the keeper's `copied` corrects that. """
		sent = self.state(conversation)
		if sent.refused or not transcript.is_file():
			return
		sent.folders |= {cwd} if cwd else set()
		if reason := self.scan(sent, transcript):
			sent.refused = reason
			LOG.warning("Conversation %s stays on this machine: %s", conversation[:8], reason)
			yield to_hub.Uncopy(conversation=conversation)
			return
		for name, path in transcripts.session_files(transcript):
			yield from self.file_pieces(conversation, transcript.stem, cwd, name, path)

	def scan(self, sent: Sent, transcript: Path) -> str:
		""" Reads what the transcript gained, up to its last whole line, and says why the rules keep it here,
		empty when they do not. """
		if transcript.stat().st_size < sent.scanned:
			sent.scanned = 0
		with transcript.open("rb") as file:
			file.seek(sent.scanned)
			while data := file.read(SCAN_BYTES):
				whole = data[:data.rfind(b"\n") + 1]
				if not whole:
					break
				sent.scanned += len(whole)
				file.seek(sent.scanned)
				sent.folders |= transcripts.folders_in(whole)
				if reason := self.rules.refusal(sent.folders, whole):
					return reason
		return self.rules.refusal(sent.folders, b"")

	def file_pieces(self, conversation: str, session: str, cwd: str, name: str, path: Path) -> Iterator[to_runner.Copy]:
		sent = self.state(conversation)
		size, held = path.stat().st_size, sent.sizes.get(name, 0)
		restart = size < held
		held = 0 if restart else held
		with path.open("rb") as file:
			file.seek(held)
			while held < size and (data := file.read(min(PIECE_BYTES, size - held))):
				yield to_runner.Copy(
					conversation=conversation, session=session, cwd=cwd, file=name, offset=held, size=size,
					data=base64.b64encode(data).decode(), restart=True if restart and not held else msgspec.UNSET,
				)
				held += len(data)
				sent.sizes[name] = held

