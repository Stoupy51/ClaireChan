""" The hub the PC app serves beside itself when `hub.toml` has this PC listen for it, in a process of its own,
started again whenever it stops, as the unit of `deploy/` does on a server. """
# Imports
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QTimer

from clairechan.claude_code import NO_WINDOW
from clairechan.config import APP_DATA
from clairechan.hub.settings import HubSettings

# Constants
LOG_FILE: Path = APP_DATA / "hub.log"
RETRY_MS: int = 30_000
""" How long a stopped hub may wait before it starts again, such as for the VPN's address to exist. """


# Classes
class HubService(QObject):
	""" The hub's process, which ends by itself once the app has, however the app ended. """

	def __init__(self, parent: QObject, tls: Path) -> None:
		super().__init__(parent)
		self.certificate = tls / "fullchain.pem"
		self.process: subprocess.Popen[bytes] | None = None
		timer = QTimer(self, interval=RETRY_MS)
		timer.timeout.connect(self.keep_running)
		timer.start()
		self.keep_running()

	def keep_running(self) -> None:
		""" Starts the hub unless it runs, once its certificate is there. """
		if (self.process and self.process.poll() is None) or not self.certificate.exists():
			return
		with LOG_FILE.open("ab") as log:
			self.process = subprocess.Popen(
				[sys.executable, "-m", "clairechan.hub.cli", "serve", "--while-running", str(os.getpid())],
				stdin=subprocess.DEVNULL, stdout=log, stderr=log, creationflags=NO_WINDOW,
			)


# Functions
def reached(edited: list[str]) -> bool:
	""" Whether a change is to the hub the app serves, whose process only starts again with the app. """
	return bool(HubSettings.load().listen) and any(Path(path).parent == Path(__file__).parent for path in edited)

