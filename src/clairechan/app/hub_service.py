""" The hub the PC app serves beside itself when `hub.toml` has this PC listen for it, in a process of its own,
started again whenever it stops, as the unit of `deploy/` does on a server. """
# Imports
import os
import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QObject, QTimer

from clairechan.claude_code import NO_WINDOW
from clairechan.hub_protocol.settings import HubSettings
from clairechan.paths import APP_DATA

# Constants
LOG_FILE: Path = APP_DATA / "hub.log"
HUB_CODE: tuple[Path, ...] = (Path(__file__).parents[1] / "hub", Path(__file__).parents[1] / "hub_protocol")
""" The packages the hub's process loads, whose modules a change reaches only once the app starts the hub again. """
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
	return bool(HubSettings.load().listen) and any(is_hub_code(Path(path)) for path in edited)


def is_hub_code(path: Path) -> bool:
	""" Whether a file is a module of the hub's process, which its pages are not: it reads them at each request.

	>>> is_hub_code(HUB_CODE[0] / "store.py"), is_hub_code(HUB_CODE[1] / "events.py"), is_hub_code(HUB_CODE[0] / "static/js/main.js")
	(True, True, False)
	"""
	return path.suffix == ".py" and any(path.is_relative_to(folder) for folder in HUB_CODE)

