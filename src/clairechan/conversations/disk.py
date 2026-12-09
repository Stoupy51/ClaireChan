""" What a copy does to the files of a machine: folders and files readable by their user only, files compressed once they
stop growing, and a thread that gives way to everything else. """
# Imports
import gzip
import os
import shutil
import threading
from contextlib import suppress
from pathlib import Path

# Constants
THREAD_MODE_BACKGROUND_BEGIN: int = 0x00010000
""" What has a Windows thread run at the lowest priority, for the processor as for the disk. """


# Functions
def private_folder(folder: Path) -> None:
	""" Makes a folder and those missing above it, readable by their user only. """
	for path in reversed([path for path in (folder, *folder.parents) if not path.exists()]):
		path.mkdir(mode=0o700)


def write_private(path: Path, text: str) -> None:
	""" Replaces a file by one readable by its user only, whole even when the machine stops while it is written. """
	partial = path.with_suffix(".tmp")
	with os.fdopen(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as file:
		file.write(text)
	partial.replace(path)


def pack(path: Path) -> None:
	""" Compresses a file of a copy next to it, readable by its user only, and removes it. """
	flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
	raw = os.fdopen(os.open(path.with_name(f"{path.name}.gz"), flags, 0o600), "wb")
	with path.open("rb") as source, raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as target:
		shutil.copyfileobj(source, target)
	path.unlink()


def unpack(path: Path) -> None:
	""" Brings back a file of a copy that was compressed, when it was. """
	packed = path.with_name(f"{path.name}.gz")
	if not packed.is_file():
		return
	flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
	with gzip.open(packed, "rb") as source, os.fdopen(os.open(path, flags, 0o600), "wb") as target:
		shutil.copyfileobj(source, target)
	packed.unlink()


def lower_priority() -> None:
	""" Has the thread that calls it give way to everything else, its reads and writes included on Windows. """
	if os.name == "nt":
		import ctypes
		kernel = ctypes.WinDLL("kernel32")
		kernel.SetThreadPriority(kernel.GetCurrentThread(), THREAD_MODE_BACKGROUND_BEGIN)
		return
	setpriority = getattr(os, "setpriority", None)
	if setpriority:
		with suppress(OSError):
			setpriority(getattr(os, "PRIO_PROCESS", 0), threading.get_native_id(), 10)

