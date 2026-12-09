""" NeMo-Speech.cpp as `subprocess.Popen` starts it, which the tests of the diarization and of a meeting share. """
# Imports
import subprocess
from pathlib import Path
from typing import ClassVar

import pytest
import soundfile as sf


# Classes
class Program:
	""" NeMo-Speech.cpp as `subprocess.Popen` starts it: its runs recorded in `runs`, a diarization writing three turns,
	or what `failure` says, a `TimeoutExpired` to raise on the first wait or a code and an error output to end with. """
	runs: ClassVar[list[list[str]]] = []
	failure: ClassVar[subprocess.TimeoutExpired | tuple[int, str] | None] = None

	def __init__(self, command: list[str], **options: object) -> None:
		self.command, self.returncode, self.killed = command, 0, False
		Program.runs.append(command)

	def communicate(self, timeout: float | None = None) -> tuple[str, str]:
		if self.command[2] == "pull":
			return "", ""
		if isinstance(Program.failure, subprocess.TimeoutExpired) and not self.killed:
			raise Program.failure
		if isinstance(Program.failure, tuple):
			self.returncode = Program.failure[0]
			return "", Program.failure[1]
		assert sf.info(self.command[3]).duration == pytest.approx(2.0)
		Path(self.command[self.command.index("--output") + 1]).write_text(
			"SPEAKER meeting 1 0.000 1.000 <NA> <NA> speaker_2 <NA> <NA>\n"
			"SPEAKER meeting 1 1.300 0.500 <NA> <NA> speaker_2 <NA> <NA>\n"
			"SPEAKER meeting 1 1.000 0.300 <NA> <NA> speaker_5 <NA> <NA>\n",
			encoding="utf-8",
		)
		return "", ""

	def kill(self) -> None:
		self.killed = True

