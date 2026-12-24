""" Waiting for what a test waits for, never for a fixed time. """
# Imports
import asyncio
import time
from collections.abc import Callable

from PySide6.QtCore import QCoreApplication

# Constants
TRY_EVERY_S: float = 0.005
SPACED_S: float = 0.03
""" How far apart the tries of a long wait get: each one asked of a page of Chrome takes it and the test some processor. """
WAIT_S: float = 20.0
""" Long enough for a fake agent process started on a loaded machine, and paid only by a test that fails. """


# Functions
def eventually[T](check: Callable[[], T], what: str, timeout: float = WAIT_S) -> T:
	""" Calls `check` until it returns a true value, which it returns, the Qt events running between the tries.

	>>> eventually(iter([0, 0, "done"]).__next__, "the third try")
	'done'
	>>> eventually(lambda: [], "a list that stays empty", timeout=0.05)
	Traceback (most recent call last):
	AssertionError: waited 0.05 s for a list that stays empty, last saw []
	"""
	deadline, pause = time.monotonic() + timeout, TRY_EVERY_S
	while not (value := check()):
		if time.monotonic() > deadline:
			raise AssertionError(f"waited {timeout} s for {what}, last saw {value!r}")
		if app := QCoreApplication.instance():
			app.processEvents()
		time.sleep(pause)
		pause = min(1.5 * pause, SPACED_S)
	return value


async def eventually_async[T](check: Callable[[], T], what: str, timeout: float = WAIT_S) -> T:
	""" `eventually` for a test that runs in an event loop, which keeps running between the tries. """
	deadline = time.monotonic() + timeout
	while not (value := check()):
		if time.monotonic() > deadline:
			raise AssertionError(f"waited {timeout} s for {what}, last saw {value!r}")
		await asyncio.sleep(TRY_EVERY_S)
	return value

