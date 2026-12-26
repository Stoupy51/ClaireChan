""" The timers she keeps, which ring even when her face has started again since they were set. """
# Imports
import time
from functools import partial
from pathlib import Path

import msgspec
import stouputils as stp
from PySide6.QtCore import QObject, QTimer, Signal

from clairechan.paths import APP_DATA

# Constants
PENDING: Path = APP_DATA / "alarms.json"
""" When each timer not rung yet rings, in seconds since the epoch, with what it was set for. """
LONGEST_S: float = 86400.0
""" The longest wait asked of Qt at once, which refuses one of more than 24 days. """


# Classes
class Alarm(msgspec.Struct, frozen=True, array_like=True):
	""" A timer not rung yet, written to `PENDING` as `[due, label]`. """
	due: float
	label: str


class Alarms(QObject):
	rang = Signal(str)
	""" A timer ended, with what it was set for. """

	def __init__(self) -> None:
		super().__init__()
		self.pending: list[Alarm] = []

	def start(self, seconds: int, label: str) -> None:
		""" Rings after `seconds`, from the Qt thread. """
		self.arm(time.time() + seconds, label)

	def resume(self) -> None:
		""" Arms again the timers a previous run left pending, those due since ringing at once. """
		pending = msgspec.json.decode(PENDING.read_bytes(), type=list[Alarm]) if PENDING.exists() else []
		for alarm in pending:
			self.arm(alarm.due, alarm.label)

	def arm(self, due: float, label: str) -> None:
		alarm = Alarm(due, label)
		self.pending.append(alarm)
		self.save()
		self.wait(alarm)

	def wait(self, alarm: Alarm) -> None:
		left = alarm.due - time.time()
		after = self.ring if left <= LONGEST_S else self.wait
		QTimer.singleShot(max(0, round(1000 * min(left, LONGEST_S))), partial(after, alarm))

	def ring(self, alarm: Alarm) -> None:
		self.pending.remove(alarm)
		self.save()
		self.rang.emit(alarm.label)

	def save(self) -> None:
		with stp.super_open(PENDING, "wb") as file:
			file.write(msgspec.json.encode(self.pending))


# Constants
ALARMS: Alarms = Alarms()
""" The timers set by voice or by the session. """

