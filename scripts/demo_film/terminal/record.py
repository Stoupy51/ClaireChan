""" Records a real Claude Code session into an asciinema v2 cast, which the scenes replay in xterm.js.

Run from the ClaireChan folder: .venv\\Scripts\\python.exe scripts/demo_film/terminal/record.py <repo> <settings.json> <out.cast>
The session runs Haiku in <repo>, answers its first permission dialog with Enter, and stops once the turn is over.
"""
# Imports
import json
import os
import shutil
import sys
import time
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass, field
from pathlib import Path
from queue import Empty, Queue
from threading import Thread

import pyte
from winpty import PtyProcess

# Constants
COLUMNS: int = 96
ROWS: int = 30
PROMPT: str = "fix the export bug, run the tests, then push"
DIALOG: str = "Do you want to proceed?"
FILMED: str = "This session is filmed for a demo: write in English, run each shell command alone, and end with one short sentence."
QUIET_S: float = 10.0
""" Seconds without output after the dialog was answered that mean the turn ended. """


# Classes
# Mutable because pump() appends every chunk the session prints to events and moves last_output.
@dataclass
class Recording:
	""" What the session printed, each chunk with its second from the start. """
	pty: PtyProcess
	screen: pyte.Screen = field(default_factory=lambda: pyte.Screen(COLUMNS, ROWS))
	events: list[tuple[float, str]] = field(default_factory=list[tuple[float, str]])
	start: float = field(default_factory=time.monotonic)
	last_output: float = field(default_factory=time.monotonic)

	chunks: Queue[str] = field(default_factory=Queue[str])

	def __post_init__(self) -> None:
		# PtyProcess.read blocks until the session prints, so it runs on a thread of its own
		Thread(target=self.read_forever, daemon=True).start()

	def read_forever(self) -> None:
		while self.pty.isalive():
			self.chunks.put(self.pty.read(65536))

	def pump(self, done: Callable[[], bool], limit_s: float) -> None:
		stream = pyte.Stream(self.screen)
		deadline: float = time.monotonic() + limit_s
		while time.monotonic() < deadline and not done():
			try:
				chunk: str = self.chunks.get(timeout=0.1)
			except Empty:
				continue
			self.last_output = time.monotonic()
			self.events.append((self.last_output - self.start, chunk))
			stream.feed(chunk)

	def text(self) -> str:
		return "\n".join(self.screen.display)


# Functions
def main(repo: Path, settings: Path, out: Path) -> None:
	claude: str = shutil.which("claude") or "claude"
	# Any CLAUDE variable of the session running this script would join the recorded one to it
	variables: dict[str, str] = {key: value for key, value in os.environ.items() if not key.startswith("CLAUDE")}
	argv: list[str] = [claude, "--model", "haiku", "--settings", str(settings), "--permission-mode", "default",
		"--append-system-prompt", FILMED]
	recording = Recording(PtyProcess.spawn(argv, cwd=str(repo), env=variables, dimensions=(ROWS, COLUMNS)))

	try:
		recording.pump(lambda: False, limit_s=8)
		recording.pty.write(PROMPT)
		recording.pump(lambda: False, limit_s=0.6)
		recording.pty.write("\r")
		# Every permission dialog is answered Yes after 3 s, until the turn has been quiet for QUIET_S
		while recording.pty.isalive():
			recording.pump(lambda: DIALOG in recording.text() or time.monotonic() - recording.last_output > QUIET_S, limit_s=180)
			if DIALOG not in recording.text():
				break
			recording.pump(lambda: False, limit_s=3)
			recording.pty.write("\r")
			recording.pump(lambda: DIALOG not in recording.text(), limit_s=10)
	finally:
		save(recording, out)
		# The session may have quit on its own, and killing a process that is gone is refused
		with suppress(PermissionError):
			recording.pty.terminate(force=True)


def save(recording: Recording, out: Path) -> None:
	with out.open("w", encoding="utf-8") as file:
		file.write(json.dumps({"version": 2, "width": COLUMNS, "height": ROWS}) + "\n")
		file.writelines(json.dumps([round(at, 4), "o", data]) + "\n" for at, data in recording.events)
	out.with_suffix(".txt").write_text(recording.text(), encoding="utf-8")


if __name__ == "__main__":
	main(Path(sys.argv[1]), Path(sys.argv[2]), Path(sys.argv[3]))

