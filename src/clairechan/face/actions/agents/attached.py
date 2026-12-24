""" The terminal of a sister session, opened out of sight with `claude attach` for as long as something is typed into it. """
# Imports
import logging
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import TYPE_CHECKING

import pyte
from winpty import PtyProcess

from clairechan.claude_code import background, environment, terminal
from clairechan.face.actions.agents.listing import listed

if TYPE_CHECKING:
	from clairechan.face.actions.agents.children import Children

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
ATTACH_S: float = 20.0
""" How long a child's terminal has to draw its prompt box. """
SUBMIT_S: float = 3.0
""" How long the terminal stays open after its last key, so that the child takes it. """


# Functions
def type_into(child_id: str, text: str, config: Path | None) -> bool:
	""" Types the text into the child and sends it, and says whether it could. """
	with attached(child_id, config) as pty:
		if pty:
			pty.write(terminal.PASTE.format(text))
			time.sleep(terminal.PASTE_DELAY_MS / 1000)
			pty.write("\r")
			time.sleep(SUBMIT_S)
		return pty is not None


def leave_running_later(children: Children, child_id: str) -> None:
	""" Has the commands the child's turn waits for go on in the background, on a thread of its own. """
	threading.Thread(target=leave_running, args=(children, child_id), daemon=True).start()


def leave_running(children: Children, child_id: str) -> None:
	with children.restarting:
		child = listed().get(child_id)
		if not child or not child.awake or child.waiting:
			return
		with attached(child_id, child.config) as pty:
			if pty:
				pty.write(terminal.BACKGROUND)
				time.sleep(SUBMIT_S)
			else:
				LOG.warning("The terminal of the sister session %s did not open to leave its command running", child_id)


@contextmanager
def attached(child_id: str, config: Path | None) -> Generator[PtyProcess | None]:
	""" The child's terminal once it takes input, None when it does not in time. """
	screen = pyte.Screen(200, 50)
	output = pyte.Stream(screen)
	ready = threading.Event()
	argv = [*terminal.UTF8, *background.ATTACH, child_id]
	pty = PtyProcess.spawn(argv, env=environment(config), dimensions=(screen.lines, screen.columns))

	def read() -> None:
		# Read until it closes, so that the terminal never blocks on a full pipe
		with suppress(EOFError, OSError):
			while True:
				output.feed(pty.read(4096))
				if terminal.takes_input(terminal.screen_text(screen)):
					ready.set()

	threading.Thread(target=read, daemon=True).start()
	try:
		yield pty if ready.wait(ATTACH_S) else None
	finally:
		# The attach may end on its own while winpty kills it, which Windows then refuses
		with suppress(PermissionError):
			pty.close(force=True)

