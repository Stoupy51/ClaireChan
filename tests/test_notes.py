""" The notes Claude writes to the user before a tool call, which no hook tells: read in the transcript as it grows, and told with
the hooks of their turn. """
# Imports
import base64
import json
from pathlib import Path

import pytest
from claude_hooks import body
from PySide6.QtCore import QObject, Signal
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.app.sessions.hook_server import reply
from clairechan.app.sessions.notes import Notes
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import hooks
from clairechan.claude_code.thinking import Thought

# Constants
NOTE: str = base64.b64encode(b"\x12\x11\x08$8\x01B\tnarration\x12\x0c").decode()
REASONING: str = base64.b64encode(b"\x12\x10\x08$8\x01B\x08thinking\x12\x0c").decode()
""" The start of the signature of a note, and of reasoning. """


# Classes
class Server(QObject):
	""" Stands in for the hook server. """
	received = Signal(str, object)


class Turn:
	""" A session's hooks and transcript, and what the core is told of them: each text shown, and the name of any other event. """

	def __init__(self, transcript: Path) -> None:
		self.transcript = transcript
		self.server = Server()
		self.notes = Notes(self.server.received)
		self.notes.posted.connect(self.keep)
		self.notes.thought.connect(self.keep_thought)
		self.told: list[str] = []

	def keep(self, conversation: str, told: hooks.Event) -> None:
		assert (conversation, told.session_id) == ("c1", "s1")
		self.told.append(told.delta if isinstance(told, hooks.MessageDisplay) else type(told).__name__)

	def keep_thought(self, _conversation: str, thought: Thought) -> None:
		self.told.append(f"thought: {thought.text}")

	def hook(self, name: str, **fields: object) -> None:
		given = body(name, transcript_path=str(self.transcript), **fields)
		reply(self.server.received, "c1", given, lambda _tool, _input: None, StreamSession)

	def call(self, use: str, **fields: object) -> None:
		self.hook("PreToolUse", tool_name="Bash", tool_input={}, tool_use_id=use, **fields)

	def write(self, *blocks: JsonDict, display: str = "updates") -> None:
		""" Has Claude Code write a message in its transcript, one entry per block. """
		with self.transcript.open("a", encoding="utf-8") as file:
			for number, block in enumerate(blocks):
				shown = {"thinkingDisplay": display} if block["type"] == "thinking" else {}
				row = {"type": "assistant", "uuid": f"{file.tell()}-{number}", "message": {"content": [block]}, **shown}
				file.write(json.dumps(row) + "\n")


# Functions
def thinking(text: str, signature: str = NOTE) -> JsonDict:
	return {"type": "thinking", "thinking": text, "signature": signature}


def tool(use: str) -> JsonDict:
	return {"type": "tool_use", "id": use, "name": "Bash", "input": {}}


@pytest.fixture
def turn(app: QApplication, tmp_path: Path) -> Turn:
	return Turn(tmp_path / "s1.jsonl")


def test_a_note_is_told_while_the_call_it_introduces_still_runs_and_those_of_the_past_are_not(turn: Turn) -> None:
	turn.write(thinking("Une ancienne note."), tool("t0"))
	turn.hook("UserPromptSubmit", prompt="Il te reste quoi ?")
	turn.call("t1")
	turn.write(thinking("", REASONING), thinking("Il reste la mise en ligne.\n\n"), tool("t1"))
	eventually(lambda: len(turn.told) == 3, "the note")
	assert turn.told == ["UserPromptSubmit", "PreToolUse", "Il reste la mise en ligne."]


def test_the_last_note_of_a_turn_is_told_before_the_reply_that_ends_it(turn: Turn) -> None:
	turn.hook("UserPromptSubmit", prompt="Lance les tests.")
	turn.call("t1")
	turn.write(thinking("Je lance les tests."), tool("t1"))
	turn.hook("Stop", last_assistant_message="Ils passent.")
	assert turn.told == ["UserPromptSubmit", "PreToolUse", "Je lance les tests.", "Stop"]


def test_reasoning_shown_with_its_summaries_is_told_apart_from_the_notes_in_its_place_among_them(turn: Turn) -> None:
	turn.hook("UserPromptSubmit", prompt="Lance les tests.")
	turn.write(thinking("I should run them.", REASONING), thinking("Je lance les tests."), tool("t1"), display="summarized")
	turn.hook("Stop", last_assistant_message="Ils passent.")
	assert turn.told == ["UserPromptSubmit", "thought: I should run them.", "Je lance les tests.", "Stop"]


def test_a_session_whose_transcript_moves_during_its_turn_tells_each_note_once(turn: Turn, tmp_path: Path) -> None:
	turn.hook("UserPromptSubmit", prompt="Entre dans un worktree.")
	turn.write(thinking("Je crée le worktree."), tool("t1"))
	turn.call("t1")
	folder = tmp_path / "worktree"
	folder.mkdir()
	turn.transcript = turn.transcript.rename(folder / "s1.jsonl")
	turn.write(thinking("Je lance les tests."), tool("t2"))
	turn.hook("Stop", last_assistant_message="Ils passent.")
	assert turn.told == ["UserPromptSubmit", "Je crée le worktree.", "PreToolUse", "Je lance les tests.", "Stop"]

