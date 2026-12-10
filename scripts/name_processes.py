""" Names her processes in the task manager, `Claire Launcher`, `Core`, `Face` and `Voice`, each with her skin's icon.

The first three are copies of the venv's Python made with the DLLs beside it, as `python -m venv --copies` does.
`Claire Voice` is the AivisSpeech engine's own `run.exe`, patched in place.
Run it with ClaireChan quit, which locks these files, after another skin is chosen, after `uv sync` replaces the venv's Python
or the engine is installed again: `uv run scripts/name_processes.py path/to/rcedit-x64.exe`.
"""
# Imports
import shutil
import struct
import subprocess
import sys
from pathlib import Path

from clairechan.config import Config
from clairechan.modules import skins
from clairechan.voice.engines.aivisspeech import RUN

# Constants
ROLES: tuple[str, ...] = ("Launcher", "Core", "Face")
DLLS: tuple[str, ...] = ("python314.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll")


# Functions
def main(rcedit: str) -> None:
	base = Path(sys.base_prefix)
	scripts = Path(sys.prefix) / "Scripts"
	icon = skins.icon_file(skins.load(Config.load().skin))
	for dll in DLLS:
		shutil.copy(base / dll, scripts / dll)

	for role in ROLES:
		exe = scripts / f"Claire {role}.exe"
		shutil.copy(base / "python.exe", exe)
		patch(rcedit, exe, f"Claire {role}", icon)

	# rcedit drops what PyInstaller appends to the engine's exe, which holds its code
	engine = RUN.read_bytes()
	overlay = engine[pe_end(engine):]
	patch(rcedit, RUN, "Claire Voice", icon)
	RUN.write_bytes(RUN.read_bytes() + overlay)


def patch(rcedit: str, exe: Path, name: str, icon: Path) -> None:
	subprocess.run([
		rcedit, str(exe), "--set-icon", str(icon), "--set-file-version", "1.0.0.0", "--set-version-string", "FileDescription", name,
		"--set-version-string", "ProductName", "Claire", "--set-version-string", "OriginalFilename", exe.name,
	], check=True)


def pe_end(data: bytes) -> int:
	""" Offset just after the last section of a PE file, where its overlay starts. """
	header = struct.unpack_from("<I", data, 0x3C)[0]
	sections = struct.unpack_from("<H", data, header + 6)[0]
	optional_size = struct.unpack_from("<H", data, header + 20)[0]
	table = header + 24 + optional_size
	return max(sum(struct.unpack_from("<II", data, table + 40 * index + 16)) for index in range(sections))


if __name__ == "__main__":
	main(sys.argv[1])

