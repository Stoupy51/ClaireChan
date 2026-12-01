""" Push to talk: keys the user holds while speaking to her, read from anywhere on Windows, whatever window has the focus. """
# Imports
import ctypes
import threading
import time
from collections.abc import Callable

# Constants
POLL_S: float = 0.02
""" How often the keys are read, short enough that the first syllable said with the press is kept. """
DOWN: int = 0x8000
""" Bit of GetAsyncKeyState set while a key is down. """
PICKABLE: tuple[int, ...] = (*range(0x08, 0x5E), *range(0x60, 0xA0), *range(0xA6, 0xFF))
""" Virtual keys a shortcut may hold: all but the mouse buttons, with Ctrl, Shift and Alt once each rather than once per side. """


# Functions
def held(keys: tuple[int, ...]) -> bool:
	""" Whether every key of a non-empty shortcut is down. """
	return bool(keys) and all(ctypes.windll.user32.GetAsyncKeyState(key) & DOWN for key in keys)


def keys_down() -> tuple[int, ...]:
	return tuple(key for key in PICKABLE if ctypes.windll.user32.GetAsyncKeyState(key) & DOWN)


def watch(shortcut: Callable[[], tuple[int, ...]], holding: threading.Event, pressed: Callable[[], None]) -> None:
	""" Sets `holding` while the keys `shortcut` gives are all down and calls `pressed` as they go down, so the press shows at once.

	It reads the shortcut on each poll so a saved config applies at once.
	"""
	while True:
		if not held(shortcut()):
			holding.clear()
		elif not holding.is_set():
			holding.set()
			pressed()
		time.sleep(POLL_S)


def key_name(key: int) -> str:
	""" The name of a virtual key in the user's layout, such as "Ctrl" or "F19", which Windows does not name past F12.

	>>> key_name(0x82)
	'F19'
	"""
	if 0x70 <= key <= 0x87:
		return f"F{key - 0x6F}"
	scan = ctypes.windll.user32.MapVirtualKeyW(key, 0)
	buffer = ctypes.create_unicode_buffer(32)
	length = ctypes.windll.user32.GetKeyNameTextW(scan << 16, buffer, len(buffer))
	return buffer.value[:length].title() or f"0x{key:02X}"


def shortcut_name(keys: tuple[int, ...]) -> str:
	return " + ".join(key_name(key) for key in keys)

