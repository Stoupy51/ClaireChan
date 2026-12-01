""" Makes the venv's `Claire Launcher.exe`, `Claire Core.exe` and `Claire Face.exe`, listed by the task manager under those names.

Each is a copy of the Python that runs the venv, with its DLLs beside it as `python -m venv --copies` does, patched with rcedit.
Run it again after `uv sync` replaces the venv's Python: `uv run scripts/name_processes.py path/to/rcedit-x64.exe path/to/claire.ico`.
"""
# Imports
import shutil
import subprocess
import sys
from pathlib import Path

# Constants
ROLES: tuple[str, ...] = ("Launcher", "Core", "Face")
DLLS: tuple[str, ...] = ("python314.dll", "python3.dll", "vcruntime140.dll", "vcruntime140_1.dll")


# Functions
def main(rcedit: str, icon: str) -> None:
	base = Path(sys.base_prefix)
	scripts = Path(sys.prefix) / "Scripts"
	for dll in DLLS:
		shutil.copy(base / dll, scripts / dll)

	for role in ROLES:
		exe = scripts / f"Claire {role}.exe"
		shutil.copy(base / "python.exe", exe)
		subprocess.run([
			rcedit, str(exe), "--set-icon", icon, "--set-version-string", "FileDescription", f"Claire {role}",
			"--set-version-string", "ProductName", "Claire", "--set-version-string", "OriginalFilename", exe.name,
		], check=True)


if __name__ == "__main__":
	main(sys.argv[1], sys.argv[2])

