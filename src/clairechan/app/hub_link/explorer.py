""" What File Explorer does for the hub's page: it shows one of the PC's files, and tells where an item dropped into the page lies.
A browser gives the page a dropped file's name, size and date,
never its path, so the PC looks for it among what File Explorer shows, where a drag starts: the selected items of its windows,
then the folders they show, the desktop and the downloads. """
# Imports
import subprocess
import sys
from pathlib import Path

from clairechan.hub_protocol.to_runner import Dropped

# Constants
SHOWN: str = """
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$shell = New-Object -ComObject Shell.Application
foreach ($window in $shell.Windows()) {
	try {
		foreach ($item in $window.Document.SelectedItems()) { "S`t" + $item.Path }
		"F`t" + $window.Document.Folder.Self.Path
	} catch {}
}
"F`t" + [Environment]::GetFolderPath('Desktop')
"F`t" + $shell.NameSpace('shell:Downloads').Self.Path
"""
""" The PowerShell that lists, one per line, the selected items (`S`) and the folders (`F`) File Explorer shows. """
NO_WINDOW: int = getattr(subprocess, "CREATE_NO_WINDOW", 0)
SHOWN_S: float = 10.0
CLOCK_MS: float = 2000.0
""" How far a dropped file's date may be from its own on disk, which FAT keeps to 2 s. """


# Functions
def shown() -> tuple[list[Path], list[Path]]:
	""" The items selected in File Explorer's windows, and the folders it shows, none outside Windows or when it fails. """
	if sys.platform != "win32":
		return [], []
	try:
		result = subprocess.run(
			["powershell", "-NoProfile", "-NonInteractive", "-Command", SHOWN],
			capture_output=True, text=True, encoding="utf-8", timeout=SHOWN_S, creationflags=NO_WINDOW, check=False,
		)
	except (OSError, subprocess.TimeoutExpired):
		return [], []
	lines = [line.split("\t", 1) for line in result.stdout.splitlines() if "\t" in line]
	return [Path(path) for kind, path in lines if kind == "S" and path], [Path(path) for kind, path in lines if kind == "F" and path]


def matches(path: Path, item: Dropped) -> bool:
	""" Whether a path is the dropped item: its name, and for a file its size and date as the browser gave them. """
	name = item.name
	if name in ("", ".", "..") or "/" in name or "\\" in name or path.name.casefold() != name.casefold():
		return False
	if item.folder:
		return path.is_dir()

	try:
		stat = path.stat()
	except OSError:
		return False
	return path.is_file() and stat.st_size == item.size and abs(stat.st_mtime * 1000 - item.modified) <= CLOCK_MS


def locate(items: list[Dropped], selected: list[Path], folders: list[Path]) -> list[str]:
	""" The absolute path of each dropped item, the selected ones looked at first, empty for one nothing shown matches. """
	paths: list[str] = []
	for item in items:
		candidates = [*selected, *(folder / item.name for folder in folders)]
		paths.append(next((str(path.absolute()) for path in candidates if matches(path, item)), ""))
	return paths


def locate_shown(items: list[Dropped]) -> list[str]:
	""" Where the dropped items lie among what File Explorer shows now. """
	return locate(items, *shown())


def reveal(path: str) -> bool:
	""" Opens File Explorer on the folder of a file, the file selected: whether there is one. """
	file = Path(path)
	if sys.platform != "win32" or not file.is_file():
		return False
	# One string, as Explorer does not read a `/select,` argument quoted whole
	subprocess.Popen(f'explorer.exe /select,"{file}"')
	return True

