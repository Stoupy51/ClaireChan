""" Dictation: what the user said, typed where the keyboard focus is, as characters of their own whatever the keyboard layout. """
# Imports
import ctypes
import time
from ctypes import wintypes

from clairechan.voice.push_to_talk import POLL_S, ctrl_down

# Constants
INPUT_KEYBOARD: int = 1
KEYEVENTF_KEYUP: int = 0x2
KEYEVENTF_UNICODE: int = 0x4
""" The event types a character rather than a key, given as one UTF-16 unit in `wScan`. """


# Classes
class KeyboardInput(ctypes.Structure):
	_fields_ = [
		("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
		("dwExtraInfo", ctypes.c_size_t),
	]


class Input(ctypes.Structure):
	""" `INPUT`, padded to the size of its mouse member, the largest, as `SendInput` refuses any other size. """
	_fields_ = [("type", wintypes.DWORD), ("ki", KeyboardInput), ("padding", ctypes.c_ubyte * 8)]


# Functions
def type_text(text: str) -> None:
	""" Types `text` into the focused window, once Ctrl is up: held, it would turn the characters into shortcuts. """
	while ctrl_down():
		time.sleep(POLL_S)

	events = [
		Input(INPUT_KEYBOARD, KeyboardInput(wScan=unit, dwFlags=flags))
		for unit in memoryview(text.encode("utf-16-le")).cast("H")
		for flags in (KEYEVENTF_UNICODE, KEYEVENTF_UNICODE | KEYEVENTF_KEYUP)
	]
	ctypes.windll.user32.SendInput(len(events), (Input * len(events))(*events), ctypes.sizeof(Input))

