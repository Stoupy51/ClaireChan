""" The notes Claude writes to the user before a tool call. Claude Code posts no hook for them and only writes them in the transcript,
from which they are read here, and told as the texts Claude Code posts are. Its reasoning, when it shows it, is told apart. """
# Imports
from contextlib import suppress
from pathlib import Path

from PySide6.QtCore import QObject, QTimer, Signal, SignalInstance

from clairechan.claude_code import hooks
from clairechan.claude_code.progress import entry_of
from clairechan.claude_code.thinking import Thought
from clairechan.claude_code.transcripts import Tail

# Constants
READ_EVERY_MS: int = 250
""" How often the transcript is read until it holds a tool call, which Claude Code writes there after it posts its hook. """
GIVE_UP_READS: int = 120
""" After this many reads, a tool call is awaited no more, such as one of a turn that was stopped. """


# Classes
class Notes(QObject):
	""" Gives on each hook of the sessions, with the notes of the turn as they are found, before the hook that ends it. """
	posted = Signal(str, object)
	thought = Signal(str, object)
	""" A `Thought` of the turn, when Claude Code shows them. """

	def __init__(self, received: SignalInstance) -> None:
		super().__init__()
		self.turns: dict[str, Turn] = {}
		self.timer = QTimer(self, interval=READ_EVERY_MS)
		self.timer.timeout.connect(self.read_awaited)
		received.connect(self.on_hook)

	def on_hook(self, conversation: str, event: hooks.Event | Turn) -> None:
		match event:
			case Turn():
				self.turns[conversation] = event
				return
			case hooks.PreToolUse(agent_id="") | hooks.PostToolUse() | hooks.PostToolUseFailure() | hooks.TurnEnd():
				self.read(conversation, event)
			case _:
				pass
		self.posted.emit(conversation, event)

	def read(self, conversation: str, event: hooks.HookEvent) -> None:
		turn = self.turns.setdefault(conversation, Turn(event))
		# It moves to another project folder when the session enters a worktree
		turn.tail.transcript = Path(event.transcript_path)
		if isinstance(event, hooks.PreToolUse):
			turn.awaited, turn.reads_left = event.tool_use_id, GIVE_UP_READS
			self.timer.start()
		self.tell(conversation, turn)

	def read_awaited(self) -> None:
		for conversation, turn in self.turns.items():
			if turn.reads_left:
				turn.reads_left -= 1
				self.tell(conversation, turn)
		if not any(turn.reads_left for turn in self.turns.values()):
			self.timer.stop()

	def tell(self, conversation: str, turn: Turn) -> None:
		for told in turn.told():
			(self.thought if isinstance(told, Thought) else self.posted).emit(conversation, told)


class Turn:
	""" The transcript of a turn, read from where it ends when the turn starts.
	Built on the hook of the prompt, which Claude Code waits for, so that none of what the turn writes is missed. """

	def __init__(self, event: hooks.HookEvent) -> None:
		self.session = event.session_id
		self.tail = Tail(Path(event.transcript_path))
		self.tail.offset = self.tail.transcript.stat().st_size if self.tail.transcript.exists() else 0
		self.awaited = ""
		""" The last tool call posted, looked for in the transcript while there are `reads_left`. """
		self.reads_left = 0

	def told(self) -> list[hooks.MessageDisplay | Thought]:
		""" The notes and the reasoning written since the last read, in order. """
		rows: list[dict[str, object]] = []
		# A transcript that is moving to another folder is read next time
		with suppress(OSError):
			rows = self.tail.read()
		blocks = [(entry, block) for entry in filter(None, map(entry_of, rows)) for block in entry.message.content]
		if any(block.id == self.awaited for _, block in blocks):
			self.reads_left = 0

		fields = {"session_id": self.session, "transcript_path": str(self.tail.transcript)}
		return [
			written if isinstance(written, Thought)
			else hooks.MessageDisplay(message_id=entry.uuid, delta=written.text, final=True, **fields)
			for entry, block in blocks if block.type == "thinking" and (written := entry.written(block))
		]

