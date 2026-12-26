""" The terminal of a background session, opened out of sight with `claude attach` for as long as something is typed into it. """
# Imports
import os
import sys
import threading
import time
from collections.abc import Callable, Generator, Mapping
from contextlib import contextmanager, suppress
from pathlib import Path
from typing import Protocol

import pyte

from clairechan.claude_code import background, environment, terminal

# Constants
ATTACH_S: float = 20.0
""" How long a session's terminal has to draw its prompt box, or the dialog it waits in. """
SUBMIT_S: float = 3.0
""" How long the terminal stays open after its last key, so that the session takes it. """


# Classes
class Terminal(Protocol):
	""" A pseudo-terminal a program runs in. """

	def read(self, size: int, /) -> str: ...

	def write(self, text: str, /) -> object: ...

	def close(self, *, force: bool) -> None: ...


if sys.platform == "win32":
	from winpty import PtyProcess

	def spawn(argv: list[str], env: Mapping[str, str], lines: int, columns: int) -> Terminal:
		return PtyProcess.spawn([*terminal.UTF8, *argv], env=dict(env), dimensions=(lines, columns))
else:
	import codecs
	import fcntl
	import pty
	import signal
	import struct
	import termios

	class Forked:
		""" The program as a child process whose terminal is the other end of `master`. """

		def __init__(self, argv: list[str], env: Mapping[str, str], lines: int, columns: int) -> None:
			self.decoder = codecs.getincrementaldecoder("utf-8")("replace")
			self.pid, self.master = pty.fork()
			if not self.pid:
				# A program that does not start must never leave a second copy of this process running
				with suppress(OSError):
					os.execvpe(argv[0], argv, dict(env))
				os._exit(127)
			fcntl.ioctl(self.master, termios.TIOCSWINSZ, struct.pack("HHHH", lines, columns, 0, 0))

		def read(self, size: int) -> str:
			return self.decoder.decode(os.read(self.master, size))

		def write(self, text: str) -> object:
			return os.write(self.master, text.encode())

		def close(self, *, force: bool) -> None:
			with suppress(ProcessLookupError):
				os.kill(self.pid, signal.SIGKILL if force else signal.SIGTERM)
			os.waitpid(self.pid, 0)
			os.close(self.master)

	def spawn(argv: list[str], env: Mapping[str, str], lines: int, columns: int) -> Terminal:
		return Forked(argv, env, lines, columns)


# Functions
def type_into(child_id: str, text: str, config: Path | None) -> bool:
	""" Types the text into the session and sends it, and says whether it could. """
	with attached(child_id, config) as opened:
		if opened:
			opened.write(terminal.PASTE.format(text))
			time.sleep(terminal.PASTE_DELAY_MS / 1000)
			opened.write("\r")
			time.sleep(SUBMIT_S)
		return opened is not None


def press(child_id: str, key: str, config: Path | None, ready: Callable[[str], bool] = terminal.takes_input) -> bool:
	""" Presses a key in the session's terminal, such as `terminal.BACKGROUND`, once its screen is `ready` for it,
	and says whether it could. """
	with attached(child_id, config, ready) as opened:
		if opened:
			opened.write(key)
			time.sleep(SUBMIT_S)
		return opened is not None


@contextmanager
def attached(
	child_id: str, config: Path | None, ready: Callable[[str], bool] = terminal.takes_input,
) -> Generator[Terminal | None]:
	""" The session's terminal once its screen is `ready`, None when it is not in time.
	A large session started again after a long pause first asks how to resume: it does from a summary. """
	screen = terminal.Screen(200, 50)
	output = pyte.Stream(screen)
	shown = threading.Event()
	opened = spawn([*background.ATTACH, child_id], environment(config), screen.lines, screen.columns)

	def read() -> None:
		resume_answered = False
		# Read until it closes, so that the terminal never blocks on a full pipe
		with suppress(EOFError, OSError):
			while True:
				output.feed(opened.read(4096))
				if terminal.asks_to_resume(screen.text()):
					if not resume_answered:
						resume_answered = True
						opened.write(terminal.ENTER)
				elif ready(screen.text()):
					shown.set()

	threading.Thread(target=read, daemon=True).start()
	try:
		yield opened if shown.wait(ATTACH_S) else None
	finally:
		# The attach may end on its own while winpty kills it, which Windows then refuses
		with suppress(PermissionError):
			opened.close(force=True)

