""" A window of the tests' own that the test of the hidden desktops clicks, types into and saves with Ctrl+S: Notepad keeps the
user's tabs from one run to the next and opens them again, and a tab of a deleted folder stops it with a dialog. """
# Imports
import ctypes
import sys
from ctypes import windll, wintypes
from pathlib import Path

# Constants
VISIBLE_WINDOW: int = 0x10CF0000
""" `WS_OVERLAPPEDWINDOW | WS_VISIBLE`: a window with its frame, at the top left corner, which fills the test's capture. """
ES_MULTILINE: int = 0x0004
WM_KEYDOWN: int = 0x0100
VK_CONTROL: int = 0x11
HELD: int = 0x8000
""" The bit of `GetKeyState` that says a key is down. """


# Functions
def main(path: Path) -> None:
	""" An edit field as the window itself, and Ctrl+S, which an edit field ignores, writing its text to `path`. """
	field = windll.user32.CreateWindowExW(0, "EDIT", "", VISIBLE_WINDOW | ES_MULTILINE, 0, 0, 640, 480, None, None, None, None)
	message = wintypes.MSG()
	while windll.user32.GetMessageW(ctypes.byref(message), None, 0, 0) > 0:
		if message.message == WM_KEYDOWN and message.wParam == ord("S") and windll.user32.GetKeyState(VK_CONTROL) & HELD:
			text = ctypes.create_unicode_buffer(windll.user32.GetWindowTextLengthW(field) + 1)
			windll.user32.GetWindowTextW(field, text, len(text))
			path.write_text(text.value, encoding="utf-8")
			continue
		windll.user32.TranslateMessage(ctypes.byref(message))
		windll.user32.DispatchMessageW(ctypes.byref(message))


if __name__ == "__main__":
	main(Path(sys.argv[1]))

