""" Whether the user is there: their last input, the window in front and a full screen application. """
# Imports
import ctypes
from ctypes import windll, wintypes

# Constants
GWL_STYLE: int = -16
WS_CAPTION: int = 0xC00000
""" The style bits of a window with a title bar. """
MONITOR_DEFAULTTONEAREST: int = 2


# Classes
class LastInput(ctypes.Structure):
	""" `LASTINPUTINFO`, the time of the user's last key press or mouse move. """
	_fields_ = (("size", wintypes.UINT), ("ticks", wintypes.DWORD))


class Screen(ctypes.Structure):
	""" `MONITORINFO`, a screen's rectangle with and without its taskbar. """
	_fields_ = (("size", wintypes.DWORD), ("whole", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD))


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
	""" Whether the window in front is a full screen game, video or presentation.
	`SHQueryUserNotificationState` is not asked, as it may go on telling of one that ended. """
	front = windll.user32.GetForegroundWindow()
	return window_pid(front) != window_pid(windll.user32.GetShellWindow()) and fills_screen(front)


def fills_screen(window: int) -> bool:
	""" Whether a window hides the whole of its screen without a title bar, which a maximized one keeps. """
	box, screen = wintypes.RECT(), Screen(ctypes.sizeof(Screen))
	windll.user32.GetWindowRect(window, ctypes.byref(box))
	windll.user32.GetMonitorInfoW(windll.user32.MonitorFromWindow(window, MONITOR_DEFAULTTONEAREST), ctypes.byref(screen))
	covers = (
		box.left <= screen.whole.left and box.top <= screen.whole.top
		and box.right >= screen.whole.right and box.bottom >= screen.whole.bottom
	)
	return covers and windll.user32.GetWindowLongW(window, GWL_STYLE) & WS_CAPTION != WS_CAPTION

