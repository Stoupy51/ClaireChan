""" Whether the user is there: their last input, the window in front and a full screen application. """
# Imports
import ctypes
from ctypes import windll, wintypes

# Constants
FULL_SCREEN_STATES: frozenset[int] = frozenset({2, 3, 4})
""" `SHQueryUserNotificationState` values of a full screen application, a Direct3D game or a presentation. """


# Classes
class LastInput(ctypes.Structure):
	""" `LASTINPUTINFO`, the time of the user's last key press or mouse move. """
	_fields_ = (("size", wintypes.UINT), ("ticks", wintypes.DWORD))


# Functions
def idle_s() -> float:
	""" Seconds since the user last pressed a key or moved the mouse. """
	last = LastInput(ctypes.sizeof(LastInput))
	windll.user32.GetLastInputInfo(ctypes.byref(last))
	return (windll.kernel32.GetTickCount() - last.ticks) % 2**32 / 1000


def window_pid(handle: int) -> int:
	pid = wintypes.DWORD()
	windll.user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
	return pid.value


def full_screen() -> bool:
	state = ctypes.c_int()
	windll.shell32.SHQueryUserNotificationState(ctypes.byref(state))
	return state.value in FULL_SCREEN_STATES

