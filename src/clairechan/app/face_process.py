""" Her face's process as the core runs it: started with the core, and started again alone to apply a change to its code
or when it stops by itself.

Her face (`clairechan.face`: her windows, her reactions and her actions) talks to the core over a local socket.
"""
# Imports
import json
import logging
import os
import subprocess
import threading
import time
from pathlib import Path

from PySide6.QtCore import QCoreApplication, QObject, QTimer, Signal
from PySide6.QtNetwork import QLocalServer

from clairechan import launcher
from clairechan.app import INSTANCE_NAME, hub_service
from clairechan.app.changes import Changes, in_repository, reach_this_process
from clairechan.launcher import CHANGED, RESTART, SET_ASIDE
from clairechan.link import PEER, to_core, to_face

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
""" The app's own log, kept at INFO while the libraries stay at WARNING. """
FACE_START_S: float = 20.0
""" How long her face may take to say hello before the change it starts on is put aside, or it is started once more. """
FACE_SETTLED_S: float = 60.0
""" A face that ran this long before stopping by itself is not counted with the ones that stopped before it. """


# Classes
class Face(QObject):
	""" Her face, a process started again when it stops by itself or to apply a change to its code. """
	stopped = Signal(object)
	""" The process that ended, told by the thread that read its log. """
	gave_up = Signal()
	""" Her face keeps stopping, on code that is not a change to put aside. """

	def __init__(self) -> None:
		super().__init__()
		self.changes = Changes()
		self.edited: list[str] = []
		""" The files of the change her starting face applies, put aside if it does not start. """
		self.aside = os.environ.get(SET_ASIDE, "")
		""" The files of a change that broke the app and was put aside, which she tells the user once. """
		self.stops = 0
		self.closing = False
		self.ready = threading.Event()
		""" Set once a face has said hello. """
		self.server = QLocalServer(self)
		self.server.listen(f"{INSTANCE_NAME}-{os.getpid()}")
		self.server.newConnection.connect(self.on_connection)
		self.late = QTimer(self, singleShot=True, interval=round(1000 * FACE_START_S))
		self.late.timeout.connect(self.on_failed)
		self.stopped.connect(self.on_stopped)
		self.start()

	def on_connection(self) -> None:
		PEER.attach(self.server.nextPendingConnection(), to_core.DECODER.decode)

	def start(self) -> None:
		self.started_at = time.monotonic()
		self.process = subprocess.Popen(
			[launcher.role_python("Face"), "-m", "clairechan.face", self.server.serverName()],
			stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
			text=True, encoding="utf-8", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
		)
		threading.Thread(target=self.relay_log, args=(self.process,), daemon=True).start()
		self.late.start()

	def relay_log(self, process: subprocess.Popen[str]) -> None:
		""" Writes what the face logs, and the errors it prints, in the app's log until it ends. """
		assert process.stderr
		for line in process.stderr:
			LOG.info("Face: %s", line.rstrip())
		self.stopped.emit(process)

	def apply_changes(self) -> None:
		""" Starts again what runs the code the session changed, if it did: her face alone, or the whole app. """
		edited = self.changes.edited()
		if not edited:
			return
		if reach_this_process(edited) or hub_service.reached(edited):
			LOG.info("Restarting the app for: %s", ", ".join(edited))
			restart(json.dumps({"files": in_repository(edited), "since": self.changes.since}))
			return

		LOG.info("Restarting her face for: %s", ", ".join(edited))
		self.edited = in_repository(edited)
		self.replace()

	def replace(self) -> None:
		old = self.process
		self.start()
		old.kill()

	def on_hello(self) -> None:
		LOG.info("Her face is there, %.1f s after it started", time.monotonic() - self.started_at)
		self.late.stop()
		self.ready.set()
		self.changes.applied()
		self.edited = []
		if self.aside:
			PEER.send(to_face.SetAside(reason=self.aside))
			self.aside = ""

	def on_stopped(self, process: subprocess.Popen[str]) -> None:
		if process is self.process and not self.closing:
			self.on_failed()

	def on_failed(self) -> None:
		""" Her face stopped by itself or did not say hello in time: its change is put aside, or it starts again a few times. """
		if self.edited:
			LOG.error("Her face does not start on this change, put aside: %s", ", ".join(self.edited))
			launcher.set_aside(self.edited, self.changes.since)
			self.aside = ", ".join(Path(file).name for file in self.edited)
			self.edited = []
		else:
			self.stops = self.stops + 1 if time.monotonic() - self.started_at < FACE_SETTLED_S else 1
			LOG.error("Her face stopped by itself, %s time in a row", self.stops)
			if self.stops >= launcher.MAX_CRASHES:
				self.gave_up.emit()
				return
		self.replace()

	def close(self) -> None:
		self.closing = True
		self.process.kill()


# Functions
def restart(change: str) -> None:
	""" Quits for the launcher to start the app again on its changed code. """
	print(CHANGED + change, flush=True)
	QCoreApplication.exit(RESTART)

