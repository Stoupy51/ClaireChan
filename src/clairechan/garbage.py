""" The cyclic garbage collector, run on the Qt thread.

Python's collector runs on whichever thread allocates when its counts pass their thresholds. A reference cycle that holds a QObject
is then freed off the Qt thread, and Qt crashes later, at a random point of whatever runs. The processes turn the automatic
collection off and have the Qt thread collect instead.
"""
# Imports
import gc

from PySide6.QtCore import QCoreApplication, QTimer

# Constants
CHECK_MS: int = 100
""" How often the Qt thread looks at the collector's counts. """


# Functions
def collect_on_qt_thread() -> QTimer:
	""" Turns off the automatic collection, and has the Qt thread run it whenever a generation passes its threshold.

	Called once the application exists, whose timer it is. """
	gc.disable()
	timer = QTimer(QCoreApplication.instance(), interval=CHECK_MS)
	timer.timeout.connect(collect_due)
	timer.start()
	return timer


def collect_due() -> None:
	""" Collects the oldest generation whose count passed its threshold, with the younger ones. """
	for generation in (2, 1, 0):
		if gc.get_count()[generation] > gc.get_threshold()[generation]:
			gc.collect(generation)
			return

