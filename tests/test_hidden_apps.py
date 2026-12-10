""" The programs on hidden desktops, whose windows an action reaches from a thread that joins their desktop. """
# Imports
import sys
import threading
from collections.abc import Callable
from types import SimpleNamespace

import pytest

from clairechan.face.actions.hidden import apps as hidden_apps


# Functions
@pytest.mark.skipif(sys.platform != "win32", reason="Hidden desktops are a Windows feature")
def test_a_program_whose_windows_never_answer_gives_up_the_action_instead_of_hanging_her_face(monkeypatch: pytest.MonkeyPatch) -> None:
	release = threading.Event()

	def accept(_handle: int) -> int:
		return 1

	def show(_window: int, _name: object, _size: int) -> int:
		return 0

	def visible(_window: int) -> int:
		return 1

	def enumerate_windows(_handle: int, visit: Callable[[int, int], bool], _argument: int) -> int:
		return visit(1, 0)

	def hang(_windows: list[int]) -> str:
		release.wait(timeout=10)
		return "Done."

	user32 = SimpleNamespace(
		SetThreadDesktop=accept, GetClassNameW=show, IsWindowVisible=visible, EnumDesktopWindows=enumerate_windows,
		CloseDesktop=accept,
	)
	monkeypatch.setattr(hidden_apps, "windll", SimpleNamespace(user32=user32))
	monkeypatch.setattr(hidden_apps, "opened", accept)
	monkeypatch.setattr(hidden_apps, "DESKTOP_S", 0.05)
	assert hidden_apps.on_desktop(1, hang) == "The program does not answer."
	release.set()

