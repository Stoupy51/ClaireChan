""" The programs that `hidden_desktop` runs on desktops of their own: looked at, clicked and typed into by window messages.

Only those desktops are opened, so no window of the user's is ever reached.
"""
# Imports
import ctypes
import sys
import threading
import time
from collections.abc import Callable
from ctypes import windll, wintypes
from pathlib import Path

import stouputils as stp
from PySide6.QtGui import QImage, QPainter

from clairechan import hidden_desktop
from clairechan.face.actions.desktop import service as desktop
from clairechan.face.actions.report import Answer, Picture
from clairechan.i18n import tr
from clairechan.paths import CAPTURES

# Constants
COMMAND: str = f'"{Path(sys.executable).with_name("python.exe")}" -m clairechan.hidden_desktop'
""" What starts a program on a hidden desktop, followed by the program and its arguments. """
OVERLAYS: tuple[str, ...] = ("UAC", "Shell_")
""" Starts of the classes of the windows Windows itself puts on every desktop. """
SETTLE_S: float = 0.3
""" Time a program is given to take what was posted to it, before the answer lets the session look. """
DESKTOP_S: float = 30.0
""" How long an action waits for the windows of a program, which a program that hangs never answers. """
BUTTONS: dict[int, tuple[int, int, int]] = {1: (0x0201, 0x0202, 0x01), 2: (0x0207, 0x0208, 0x10), 3: (0x0204, 0x0205, 0x02)}
""" The press and release messages of the left, middle and right buttons, and the flag that says each is held. """
WM_MOUSEMOVE: int = 0x0200
WM_KEYDOWN: int = 0x0100
WM_CHAR: int = 0x0102
WM_SYSKEYDOWN: int = 0x0104
ALT: int = 0x12
RELEASED: int = 0xC0000001
""" The `lParam` of a key release: the key was down, and goes up. """
KEYS: dict[str, int] = {
	"ctrl": 0x11, "shift": 0x10, "alt": ALT, "enter": 0x0D, "tab": 0x09, "escape": 0x1B, "backspace": 0x08, "delete": 0x2E,
	"space": 0x20, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
	**{f"f{number}": 0x6F + number for number in range(1, 13)},
	**{character: ord(character.upper()) for character in "abcdefghijklmnopqrstuvwxyz0123456789"},
}


# Classes
class GuiThreadInfo(ctypes.Structure):
	_fields_ = [
		("cbSize", wintypes.DWORD), ("flags", wintypes.DWORD), ("hwndActive", wintypes.HWND), ("hwndFocus", wintypes.HWND),
		("hwndCapture", wintypes.HWND), ("hwndMenuOwner", wintypes.HWND), ("hwndMoveSize", wintypes.HWND),
		("hwndCaret", wintypes.HWND), ("rcCaret", wintypes.RECT),
	]


# Functions
def screenshot(app: int) -> Answer:
	""" The program's windows where its desktop has them, so that a pixel of the picture is the one `click` takes. """
	def paint(windows: list[int]) -> Answer:
		rects = [rectangle(hwnd) for hwnd in windows]
		canvas = QImage(max(rect.right for rect in rects), max(rect.bottom for rect in rects), QImage.Format.Format_RGB32)
		canvas.fill(0)
		painter = QPainter(canvas)
		for hwnd, rect in reversed(list(zip(windows, rects, strict=True))):
			painter.drawImage(rect.left, rect.top, desktop.draw(hwnd))
		painter.end()

		CAPTURES.mkdir(parents=True, exist_ok=True)
		path = capture_of(app)
		canvas.save(str(path))
		return Picture(said=tr(f"Drawn in {path}.", f"Dessiné dans {path}."), path=path)

	return on_desktop(app, paint)


def click(app: int, x: int, y: int, button: int = 1) -> Answer:
	def press(windows: list[int]) -> str:
		hwnd = next((hwnd for hwnd in windows if inside(rectangle(hwnd), x, y)), None)
		if hwnd is None:
			return tr(f"No window of the program is at {x}, {y}.", f"Aucune fenêtre du programme n'est en {x}, {y}.")

		# Down to the innermost control under the point, which is the one a real click would reach
		while True:
			point = wintypes.POINT(x, y)
			windll.user32.ScreenToClient(hwnd, ctypes.byref(point))
			child = windll.user32.RealChildWindowFromPoint(hwnd, point)
			if not child or child == hwnd:
				break
			hwnd = child

		down, up, held = BUTTONS[button]
		for message, flags in ((WM_MOUSEMOVE, 0), (down, held), (up, 0)):
			windll.user32.PostMessageW(hwnd, message, flags, point.y << 16 | point.x & 0xFFFF)
		time.sleep(SETTLE_S)
		return tr("Clicked.", "J'ai cliqué.")

	return on_desktop(app, press)


def write(app: int, text: str) -> Answer:
	def post(windows: list[int]) -> str:
		hwnd = focused(windows[0])
		for unit in memoryview(text.replace("\n", "\r").encode("utf-16-le")).cast("H"):
			windll.user32.PostMessageW(hwnd, WM_CHAR, unit, 1)
		time.sleep(SETTLE_S)
		return tr("Typed.", "J'ai écrit.")

	return on_desktop(app, post)


def press_keys(app: int, keys: str) -> Answer:
	""" Presses a key, with the modifiers written before it, such as "ctrl+shift+p". """
	names = keys.lower().replace(" ", "").split("+")
	if unknown := [name for name in names if name not in KEYS]:
		return tr(f"Unknown key: {unknown[0]}.", f"Touche inconnue : {unknown[0]}.")
	*modifiers, key = [KEYS[name] for name in names]

	def post(windows: list[int]) -> str:
		hwnd = focused(windows[0])
		# A posted key leaves the modifiers up: the program reads them from its input state, which this thread shares for the time
		target = windll.user32.GetWindowThreadProcessId(hwnd, None)
		mine = windll.kernel32.GetCurrentThreadId()
		windll.user32.PeekMessageW(ctypes.byref(wintypes.MSG()), None, 0, 0, 0)
		windll.user32.AttachThreadInput(mine, target, 1)
		state = (ctypes.c_ubyte * 256)()
		for modifier in modifiers:
			state[modifier] = 0x80
		windll.user32.SetKeyboardState(state)

		down = WM_SYSKEYDOWN if ALT in modifiers else WM_KEYDOWN
		windll.user32.PostMessageW(hwnd, down, key, 1)
		windll.user32.PostMessageW(hwnd, down + 1, key, RELEASED)
		time.sleep(SETTLE_S)

		windll.user32.SetKeyboardState((ctypes.c_ubyte * 256)())
		windll.user32.AttachThreadInput(mine, target, 0)
		return tr(f"Pressed {keys}.", f"J'ai appuyé sur {keys}.")

	return on_desktop(app, post)


def close(app: int) -> str:
	""" Ends the program and everything it started. """
	if not (handle := opened(app)):
		return missing(app)
	windll.user32.CloseDesktop(handle)
	stp.kill_process_tree(app)
	capture_of(app).unlink(missing_ok=True)
	return tr("Closed.", "Fermé.")


def on_desktop(app: int, act: Callable[[list[int]], Answer]) -> Answer:
	""" What `act` answers for the program's windows, the front one first, on a new thread that joins their desktop,
	the only way to reach them. """
	if not (handle := opened(app)):
		return missing(app)
	answers: list[Answer] = []

	def visit() -> None:
		windll.user32.SetThreadDesktop(handle)
		windows: list[int] = []

		def keep(hwnd: int, _: int) -> bool:
			name = ctypes.create_unicode_buffer(256)
			windll.user32.GetClassNameW(hwnd, name, len(name))
			if windll.user32.IsWindowVisible(hwnd) and not name.value.startswith(OVERLAYS):
				windows.append(hwnd)
			return True

		windll.user32.EnumDesktopWindows(handle, desktop.WINDOW_VISITOR(keep), 0)
		waiting = tr("The program shows no window yet.", "Le programme ne montre pas encore de fenêtre.")
		answers.append(act(windows) if windows else waiting)

	thread = threading.Thread(target=visit)
	thread.start()
	thread.join(timeout=DESKTOP_S)
	if thread.is_alive():
		return tr("The program does not answer.", "Le programme ne répond pas.")
	windll.user32.CloseDesktop(handle)
	return answers[0]


def capture_of(app: int) -> Path:
	return CAPTURES / f"hidden{app}.png"


def opened(app: int) -> int:
	""" A handle on the program's desktop, 0 once the program ended. """
	return windll.user32.OpenDesktopW(hidden_desktop.app_desktop(app), 0, 0, hidden_desktop.GENERIC_ALL)


def missing(app: int) -> str:
	return tr(f"No program {app} runs on a hidden desktop.", f"Aucun programme {app} ne tourne sur un bureau caché.")


def focused(window: int) -> int:
	""" The control of the window that takes the keys, the window itself when none says it does. """
	info = GuiThreadInfo(cbSize=ctypes.sizeof(GuiThreadInfo))
	windll.user32.GetGUIThreadInfo(windll.user32.GetWindowThreadProcessId(window, None), ctypes.byref(info))
	return info.hwndFocus or window


def rectangle(hwnd: int) -> wintypes.RECT:
	rect = wintypes.RECT()
	windll.user32.GetWindowRect(hwnd, ctypes.byref(rect))
	return rect


def inside(rect: wintypes.RECT, x: int, y: int) -> bool:
	return rect.left <= x < rect.right and rect.top <= y < rect.bottom

