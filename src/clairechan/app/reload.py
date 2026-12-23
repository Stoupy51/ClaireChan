""" How her core takes in new code: the followed branch is pulled, and what changed applies once nothing would be cut. """
# Imports
import threading
from typing import TYPE_CHECKING

from PySide6.QtCore import QObject, QTimer

from clairechan import updater
from clairechan.paths import ROOT
from clairechan.voice.meeting import MEETING

if TYPE_CHECKING:
	from clairechan.app.core import Core

# Constants
STOP_HOOKS_POLL_MS: int = 500
""" How often a change that waits for the Stop hooks of a turn checks them again. """


# Classes
class Reload(QObject):
	def __init__(self, core: Core) -> None:
		super().__init__(core)
		self.core = core
		self.waiting = False
		""" Her face was free while a conversation ran a turn: the code changed is applied once that turn ends. """
		self.updating = threading.Thread()
		self.follower = QTimer(self, interval=1000 * updater.CHECK_S)
		self.follower.timeout.connect(self.follow_branch)
		self.follower.start()
		self.recheck = QTimer(self, singleShot=True, interval=STOP_HOOKS_POLL_MS)
		self.recheck.timeout.connect(self.apply_when_free)

	def follow_branch(self) -> None:
		""" Pulls the followed branch in a thread, as git may take seconds: `apply_changes` reloads the changed files. """
		config = self.core.listener.config
		if (branch := config.update_branch) and not self.updating.is_alive():
			verify = {"verify": config.update_verify_signatures}
			self.updating = threading.Thread(target=updater.update, args=(ROOT, branch), kwargs=verify, daemon=True)
			self.updating.start()

	def apply_when_free(self) -> None:
		""" Reloads the code changed once no conversation runs a turn, as restarting the core would cut the turn of another
		conversation than the one her face shows. A turn that only waits for permission answers does not hold it back.
		Nothing is reloaded while a meeting is transcribed, whose sound a restart would lose. """
		asked = {request.session for request in self.core.permissions.open.values()}
		self.waiting = MEETING.running.is_set() or any(s.occupied and s not in asked for s in self.core.sessions.values())
		if self.waiting:
			return

		# A restart would cut the Stop hooks of a turn that just ended, and a git commit cut midway leaves its lock behind
		if any(session.stop_hooks_running() for session in self.core.sessions.values()):
			self.recheck.start()
		else:
			self.core.face.apply_changes()

