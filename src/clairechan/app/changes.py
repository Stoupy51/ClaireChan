""" The changes the hidden session makes to the app's code, and which process must start again to run them.

Her face (`clairechan.face`: her windows, her reactions and her actions) starts again alone in a second or two, on the same session.
A change to a module the core has loaded (the session, her ears and her voice, the servers) starts the whole app again.
A change to a data folder, built in or the user's (`clairechan.modules`), starts her face again alone.
"""
# Imports
import sys
from contextlib import suppress
from pathlib import Path

from clairechan import launcher
from clairechan.modules import BUILT_IN, MANIFESTS, USER_MODULES
from clairechan.paths import CLONE, ROOT

# Constants
PACKAGE: Path = Path(__file__).parents[1]
CONTENT: Path = BUILT_IN
""" The data folders ClaireChan ships, whose images her windows load when they are built. """
DATA: tuple[str, ...] = ("*.png", "*.toml", "*.wav", "*.ico")
""" The files of a data folder. """


# Classes
class Changes:
	""" The app's files as the running processes loaded them, compared with what they hold now. """

	def __init__(self) -> None:
		self.loaded = watched_files()
		self.since = head()
		""" The commit the running code was loaded from, after which the session's commits belong to its change. """

	def edited(self) -> list[str]:
		""" The files changed, added or deleted since they were loaded. """
		files = watched_files()
		return sorted(str(path) for path in self.loaded.keys() | files.keys() if self.loaded.get(path) != files.get(path))

	def applied(self) -> None:
		""" Takes the files as they are for what runs, once the process a change was for has started on them. """
		self.loaded = watched_files()
		self.since = head()


# Functions
def head() -> str:
	""" The commit the app's clone is on, empty for an app installed as a package, which git does not follow. """
	return launcher.git(ROOT, "rev-parse", "HEAD") if CLONE else ""


def watched_files() -> dict[Path, bytes]:
	""" The app's code and the files of the data folders, without one the session deletes while they are read. """
	paths = list(PACKAGE.rglob("*.py"))
	for folder in (CONTENT, *(USER_MODULES / kind for kind in MANIFESTS)):
		for pattern in DATA:
			paths.extend(folder.rglob(pattern))
	files: dict[Path, bytes] = {}
	for path in paths:
		with suppress(FileNotFoundError):
			files[path] = path.read_bytes()
	return files


def in_repository(files: list[str]) -> list[str]:
	""" The files of the app's clone among `files`, the ones git can put aside, none for an app installed as a package. """
	return [file for file in files if CLONE and Path(file).resolve().is_relative_to(ROOT)]


def reach_this_process(edited: list[str]) -> bool:
	""" Whether one of the files is a module the process that asks has loaded. """
	loaded = {Path(file).resolve() for module in list(sys.modules.values()) if (file := getattr(module, "__file__", None))}
	return any(Path(path).resolve() in loaded for path in edited)

