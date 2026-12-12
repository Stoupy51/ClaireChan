""" The core's asyncio loop, on a thread of its own: the engines of her headless sessions and the connection to the hub run on it.
Nothing that runs there may block it. `RELAY` brings what the engines tell to the Qt thread, which owns the sessions. """
# Imports
import asyncio
import functools
import logging
import threading
from collections.abc import Coroutine
from concurrent.futures import Future

from PySide6.QtCore import QObject, Signal

from clairechan.claude_code import stream
from clairechan.codex import protocol
from clairechan.engines.engine import Engine, Told

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
CLOSE_WAIT_S: float = 10.0
""" How long the Qt thread waits for engines to end their Claude Code, as a session restarts or the app quits. """


# Classes
class Relay(QObject):
	""" Carries what an engine tells on the loop to the Qt thread, as `told(engine, told)`. """
	told = Signal(object, object)


# Functions
@functools.cache
def loop() -> asyncio.AbstractEventLoop:
	""" The core's loop, started on a thread of its own the first time it is asked for. """
	running = asyncio.new_event_loop()
	threading.Thread(target=running.run_forever, daemon=True, name="loop").start()
	return running


def submit[T](work: Coroutine[object, object, T]) -> Future[T]:
	""" Has the loop run `work`, which the Qt thread asks of an engine or of the hub link: what fails there is logged. """
	future = asyncio.run_coroutine_threadsafe(work, loop())
	future.add_done_callback(log_failure)
	return future


def log_failure[T](future: Future[T]) -> None:
	if not future.cancelled() and (error := future.exception()):
		LOG.warning("The core's loop failed to do what it was asked: %r", error)


async def tell(engine: Engine[stream.Event] | Engine[protocol.Message], told: Told) -> None:
	""" The listener of the engines, which posts what they tell to the Qt thread. """
	RELAY.told.emit(engine, told)


# Constants
RELAY: Relay = Relay()
""" Made on the Qt thread as the module loads, and kept as long as the process: the loop's thread emits on it until the end. """

