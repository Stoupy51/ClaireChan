""" Push to talk: keys the user holds while speaking to her, read from anywhere on Windows, whatever window has the focus.

Ctrl held with them asks for dictation: what they hold is typed instead of sent to her.
"""
# Imports
import ctypes
import logging
import mmap
import threading
import time
from collections.abc import Callable
from functools import cache

# Constants
POLL_S: float = 0.02
""" How often the keys are read, short enough that the first syllable said with the press is kept. """
DOWN: int = 0x8000
""" Bit of GetAsyncKeyState set while a key is down. """
CTRL: int = 0x11
CTRL_KEYS: frozenset[int] = frozenset({CTRL, 0xA2, 0xA3})
""" Either Ctrl, then the left and the right one, as a shortcut typed in the config may name them. """
PICKABLE: tuple[int, ...] = (*range(0x08, 0x5E), *range(0x60, 0xA0), *range(0xA6, 0xFF))
""" Virtual keys a shortcut may hold: all but the mouse buttons, with Ctrl, Shift and Alt once each rather than once per side. """
REQUESTS_MAPPING: str = "ClaireChanKeys"
""" Shared memory where she asks the elevated key relay (scripts/key_relay) for her shortcuts' keys, `RELAY_KEYS` bytes.
She creates it, and any program of the session may write in it: the relay only ever reads the keys `install.ps1` let it read. """
STATE_MAPPING: str = "ClaireChanKeysState"
""" Shared memory the relay creates, which only an administrator may write and she only reads: the tick of its last copy, then
two rows of `RELAY_KEYS` bytes, the keys it read and whether each was down. She trusts it only when an administrator owns it,
as one the session made first would tell keys down that are not. """
KEYS_PER_SLOT: int = 4
PUSH_TO_TALK_SLOT: int = 0
CLOSE_KEY_SLOT: int = 1
""" Each shortcut asks for its keys in a slot of its own, as the core reads one and her face the other. """
RELAY_KEYS: int = 2 * KEYS_PER_SLOT
TICK: int = 8
SEEN: int = TICK
PRESSED: int = SEEN + RELAY_KEYS
STATE_SIZE: int = PRESSED + RELAY_KEYS
RELAY_STALE_MS: int = 500
""" Age past which the relay's copy is ignored, so a relay that stopped does not leave a key held. """
FILE_MAP_READ: int = 0x4
READ_CONTROL: int = 0x20000
SE_KERNEL_OBJECT: int = 6
OWNER_SECURITY_INFORMATION: int = 1
WIN_LOCAL_SYSTEM_SID: int = 22
WIN_BUILTIN_ADMINISTRATORS_SID: int = 26
LOG: logging.Logger = logging.getLogger("clairechan")


# Classes
class RelayState:
	""" The relay's state, opened read only while it is fresh, and closed once stale so that a relay started again may create it. """

	def __init__(self) -> None:
		self.lock = threading.Lock()
		self.mapping: int | None = None
		self.view: int | None = None

	def read(self) -> bytes | None:
		""" A fresh copy of the state, or None while no relay an administrator started writes it. """
		with self.lock:
			view = self.view or self.open()
			if view is None:
				return None
			state = ctypes.string_at(view, STATE_SIZE)
			if kernel32().GetTickCount64() - int.from_bytes(state[:TICK], "little") >= RELAY_STALE_MS:
				self.close()
				return None
			return state

	def open(self) -> int | None:
		""" The address of the state, mapped read only, if it exists and an administrator owns it. """
		mapping: int | None = kernel32().OpenFileMappingW(FILE_MAP_READ | READ_CONTROL, 0, STATE_MAPPING)
		if not mapping:
			return None

		if not owned_by_administrators(mapping):
			warn_untrusted()
			kernel32().CloseHandle(mapping)
			return None

		view: int | None = kernel32().MapViewOfFile(mapping, FILE_MAP_READ, 0, 0, STATE_SIZE)
		if not view:
			kernel32().CloseHandle(mapping)
			return None
		self.mapping, self.view = mapping, view
		return view

	def close(self) -> None:
		kernel32().UnmapViewOfFile(self.view)
		kernel32().CloseHandle(self.mapping)
		self.mapping = self.view = None


# Functions
def held(keys: tuple[int, ...], slot: int) -> bool:
	""" Whether every key of a non-empty shortcut is down, read directly or, while a window run as administrator has the focus,
	where Windows hides the keyboard from her, by the relay. """
	if not keys:
		return False
	relayed = relayed_keys(keys[:KEYS_PER_SLOT], slot)
	return all(bool(ctypes.windll.user32.GetAsyncKeyState(key) & DOWN) or key in relayed for key in keys)


def ctrl_down() -> bool:
	""" Read directly only: the relay does not read Ctrl for her. """
	return bool(ctypes.windll.user32.GetAsyncKeyState(CTRL) & DOWN)


def keys_down() -> tuple[int, ...]:
	""" The keys down, read directly only: a shortcut is recorded in her own menu, which has the focus. """
	return tuple(key for key in PICKABLE if ctypes.windll.user32.GetAsyncKeyState(key) & DOWN)


def relayed_keys(keys: tuple[int, ...], slot: int) -> set[int]:
	""" The keys the relay saw down, after asking it for these in the slot's places. """
	memory = requests()
	start = slot * KEYS_PER_SLOT
	# A code past a byte, typed in the config, would raise and end the thread that watches the keys
	wanted = bytes(key & 0xFF for key in keys).ljust(KEYS_PER_SLOT, b"\0")
	if memory[start:start + KEYS_PER_SLOT] != wanted:
		memory[start:start + KEYS_PER_SLOT] = wanted
	if (copy := relay_state().read()) is None:
		return set()
	# A key asked for since the relay's last copy is not read yet: its row of read keys still names the one before
	return {
		key for index, key in enumerate(wanted)
		if key and copy[SEEN + start + index] == key and copy[PRESSED + start + index] == 1
	}


@cache
def requests() -> mmap.mmap:
	""" Created here rather than by the relay, so that this process, not elevated, may write in it. """
	return mmap.mmap(-1, RELAY_KEYS, tagname=REQUESTS_MAPPING)


@cache
def relay_state() -> RelayState:
	return RelayState()


@cache
def kernel32() -> ctypes.WinDLL:
	""" kernel32 with the types of the handles and addresses it returns, which ctypes would cut to 32 bits. """
	library = ctypes.WinDLL("kernel32", use_last_error=True)
	library.GetTickCount64.restype = ctypes.c_uint64
	library.OpenFileMappingW.restype = ctypes.c_void_p
	library.OpenFileMappingW.argtypes = (ctypes.c_uint32, ctypes.c_int, ctypes.c_wchar_p)
	library.MapViewOfFile.restype = ctypes.c_void_p
	library.MapViewOfFile.argtypes = (ctypes.c_void_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_size_t)
	library.UnmapViewOfFile.argtypes = (ctypes.c_void_p,)
	library.CloseHandle.argtypes = (ctypes.c_void_p,)
	library.LocalFree.argtypes = (ctypes.c_void_p,)
	return library


def owned_by_administrators(handle: int) -> bool:
	""" Whether the Administrators group or SYSTEM owns a kernel object, which no process of the session, not elevated, can make. """
	advapi32 = ctypes.WinDLL("advapi32")
	owner = ctypes.c_void_p()
	descriptor = ctypes.c_void_p()
	if advapi32.GetSecurityInfo(
		ctypes.c_void_p(handle), SE_KERNEL_OBJECT, OWNER_SECURITY_INFORMATION,
		ctypes.byref(owner), None, None, None, ctypes.byref(descriptor),
	):
		return False
	try:
		return any(advapi32.IsWellKnownSid(owner, kind) for kind in (WIN_BUILTIN_ADMINISTRATORS_SID, WIN_LOCAL_SYSTEM_SID))
	finally:
		kernel32().LocalFree(descriptor)


@cache
def warn_untrusted() -> None:
	LOG.warning(f"The shared memory {STATE_MAPPING} is not the key relay's, as no administrator owns it: no key is relayed")


def watch(
	shortcut: Callable[[], tuple[int, ...]], holding: threading.Event, ctrl_held: threading.Event, pressed: Callable[[], None],
) -> None:
	""" Sets `holding` while the keys `shortcut` gives are all down and calls `pressed` as they go down, so the press shows at once.

	It sets `ctrl_held` once Ctrl joins them, unless they hold Ctrl themselves, and leaves it set until their next press.
	Ctrl joining keys already down calls `pressed` again, `ctrl_held` set before each call.
	It reads the shortcut on each poll so a saved config applies at once.
	"""
	while True:
		keys = shortcut()
		if not held(keys, PUSH_TO_TALK_SLOT):
			holding.clear()
		else:
			if not holding.is_set():
				ctrl_held.clear()
			joined = not ctrl_held.is_set() and CTRL_KEYS.isdisjoint(keys) and ctrl_down()
			if joined:
				ctrl_held.set()
			if joined or not holding.is_set():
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

