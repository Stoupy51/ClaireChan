""" The threads a session of the remote control mode starts, which hold it. A QObject is let go of on the Qt thread only:
a thread holding the last reference to its session would destroy it while Qt hands it what that thread posted, and the app crashes. """
# Imports
import threading
from collections.abc import Callable

from PySide6.QtCore import QObject

# Constants
HELD: dict[QObject, list[threading.Thread]] = {}
""" The sessions that started a thread, kept until each of theirs has ended. """


# Functions
def work(session: QObject, target: Callable[[], object], name: str) -> None:
	""" Runs `target`, which holds `session`, on a thread of its own. Called on the Qt thread, which lets go there
	of the sessions whose threads have all ended. """
	for held, threads in list(HELD.items()):
		threads[:] = [thread for thread in threads if thread.is_alive()]
		if not threads:
			del HELD[held]

	thread = threading.Thread(target=target, daemon=True, name=name)
	HELD.setdefault(session, []).append(thread)
	thread.start()

