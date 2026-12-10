""" The cyclic garbage collector, which runs on the Qt thread. """
# Imports
import gc
import threading
from collections.abc import Iterator
from typing import ClassVar

import pytest
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication
from waiting import eventually

from clairechan import garbage


# Classes
class Held(QObject):
	""" A QObject that tells the thread it is freed on. """
	freed_on: ClassVar[list[int]] = []

	def __del__(self) -> None:
		Held.freed_on.append(threading.get_ident())


# Functions
@pytest.fixture
def collecting(app: QApplication) -> Iterator[None]:
	""" The collection on the Qt thread, which no other test runs with. """
	timer = garbage.collect_on_qt_thread()
	Held.freed_on.clear()
	yield
	timer.stop()
	timer.deleteLater()
	gc.enable()


def test_a_cycle_holding_a_qobject_made_on_another_thread_is_freed_on_the_qt_thread(collecting: None) -> None:
	crowd: list[list[object]] = []

	def make_cycle() -> None:
		held = Held()
		held.itself = held  # pyright: ignore[reportAttributeAccessIssue]

	def allocate() -> None:
		make_cycle()
		crowd.extend([] for _ in range(gc.get_threshold()[0] * 2))

	thread = threading.Thread(target=allocate)
	thread.start()
	thread.join()
	eventually(lambda: Held.freed_on, "the cycle to be collected")
	assert Held.freed_on == [threading.get_ident()]

