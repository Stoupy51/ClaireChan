""" ClaireChan's modules: folders of data, such as skins, and packages of code, found by kind and by name.

A folder of data holds a TOML manifest with a `format` number, as a Minecraft resource pack holds its `pack.mcmeta`.
For one id, the folder of the user (`%APPDATA%\\ClaireChan\\<kind>\\<id>`) wins over one a package ships through the entry points of
`clairechan.content`, which wins over the one built into ClaireChan (`clairechan/content/<kind>/<id>`).
No Python is ever loaded from those folders, where the hidden session writes: code comes from packages installed beside ClaireChan,
found by the entry points of their groups, as the PyPA guide on plugins advises.

A broken module is skipped, and what went wrong waits in `PROBLEMS` for her face to tell.
"""
# Imports
import logging
import tomllib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from importlib import resources
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path

from stouputils.typing import JsonDict

from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
FORMAT: int = 1
""" The newest `format` of a manifest this version reads. """
MANIFESTS: dict[str, str] = {"skins": "skin.toml", "sounds": "sounds.toml", "characters": "character.toml"}
""" The kinds of data folders, by the folder that holds them, with the name of their manifest. """
CONTENT_GROUP: str = "clairechan.content"
""" Entry points of packages that ship data folders: each names a package holding a folder per kind, such as `skins/`. """
USER_MODULES: Path = APP_DATA
""" Where the user's own data folders go, one folder per kind. """
BUILT_IN: Path = Path(str(resources.files("clairechan") / "content"))
""" The data folders ClaireChan ships, the current skin among them. """
PROBLEMS: list[str] = []
""" What was skipped since her face last told it, in English, one line per module. """


# Classes
@dataclass(frozen=True)
class Folder:
	""" A data folder: its kind, its id, where it lies, what its manifest says, and who provides it. """
	kind: str
	id: str
	path: Path
	manifest: JsonDict
	source: str
	""" "user", "built-in", or the name of the entry point of the package that ships it. """


# Functions
def roots(kind: str) -> list[tuple[str, Path]]:
	""" The folders that hold data folders of `kind`, from the one that wins to the one that loses, each with its source. """
	packages: list[tuple[str, Path]] = []
	for entry, module in loaded(CONTENT_GROUP):
		paths: list[str] = list(getattr(module, "__path__", []))
		if paths:
			packages.append((entry.name, Path(paths[0]) / kind))
		else:
			problem(f"The content of {entry.name} ({entry.value}) is not a package")
	return [("user", USER_MODULES / kind), *packages, ("built-in", BUILT_IN / kind)]


def folders(kind: str) -> dict[str, Folder]:
	""" Every data folder of `kind`, by id: for each id the one of the source that wins, a broken one leaving its place. """
	found: dict[str, Folder] = {}
	for source, root in reversed(roots(kind)):
		for path in sorted(root.iterdir()) if root.is_dir() else []:
			if path.is_dir() and (folder := read(kind, path, source)):
				found[path.name] = folder
	return found


def find(kind: str, id: str) -> Folder | None:
	""" The data folder of `kind` called `id` that wins, None when there is none that reads. """
	for source, root in roots(kind):
		if (root / id).is_dir() and (folder := read(kind, root / id, source)):
			return folder
	return None


def located(kind: str, id: str) -> Path:
	""" The folder of the data folder of `kind` called `id` that wins, the built-in one when none reads. """
	folder = find(kind, id)
	return folder.path if folder else BUILT_IN / kind / id


def read(kind: str, path: Path, source: str) -> Folder | None:
	""" The data folder at `path`, or None with a problem told when its manifest is missing, broken, or of a newer format. """
	manifest = path / MANIFESTS[kind]
	try:
		values = tomllib.loads(manifest.read_text(encoding="utf-8"))
	except (OSError, UnicodeDecodeError, tomllib.TOMLDecodeError) as error:
		problem(f"The {kind[:-1]} {path.name} ({source}) has no readable {manifest.name}: {error}")
		return None
	match values.get("format"):
		case int() as number if 1 <= number <= FORMAT:
			return Folder(kind, path.name, path, values, source)
		case int() as number if number > FORMAT:
			problem(f"The {kind[:-1]} {path.name} ({source}) is of format {number}, which needs a newer ClaireChan")
		case other:
			problem(f"The {kind[:-1]} {path.name} ({source}) gives no format number in {manifest.name}, but {other!r}")
	return None


def chosen[T](kind: str, id: str, default: str, reader: Callable[[Folder], T]) -> T:
	""" What `reader` makes of the data folder of `kind` called `id`, else of `default`, telling why when one is missing or broken.

	Raises:
		LookupError: The default folder does not read either.
	"""
	for wanted in dict.fromkeys((id or default, default)):
		if (folder := find(kind, wanted)) is None:
			problem(f"There is no {kind[:-1]} {wanted}")
			continue
		try:
			return reader(folder)
		except ValueError as error:
			problem(f"The {kind[:-1]} {wanted} ({folder.source}) is left out: {error}")
	raise LookupError(f"The default {kind[:-1]} {default} does not read")


def readable[T](kind: str, reader: Callable[[Folder], T]) -> dict[str, T]:
	""" What `reader` makes of each data folder of `kind`, by id, those it refuses left out without a word. """
	found: dict[str, T] = {}
	for id, folder in folders(kind).items():
		try:
			found[id] = reader(folder)
		except ValueError:
			continue
	return found


def licensed(folder: Folder) -> str:
	""" The license the manifest of `folder` gives, which the menus show.

	Raises:
		ValueError: It gives none.
	"""
	license = str(folder.manifest.get("license") or "").strip()
	if not license:
		raise ValueError(f"its {MANIFESTS[folder.kind]} gives no license")
	return license


def loaded(group: str, name: str | None = None) -> Iterator[tuple[EntryPoint, object]]:
	""" What each entry point of `group` called `name` (all when None) names, loaded, a failing one skipped with a problem told. """
	for entry in sorted(entry_points(group=group), key=lambda entry: entry.name):
		if name is not None and entry.name != name:
			continue
		try:
			yield entry, entry.load()
		# A module of someone else, which may raise anything as it is imported
		except Exception as error:  # noqa: BLE001
			problem(f"The module {entry.name} ({entry.value}) does not load: {type(error).__name__}: {error}")


def problem(text: str) -> None:
	""" Keeps `text` for her face to tell, once, and logs it. """
	if text not in PROBLEMS:
		LOG.warning("%s", text)
		PROBLEMS.append(text)


def told() -> list[str]:
	""" The problems not told yet, which are then forgotten. """
	problems = PROBLEMS[:]
	PROBLEMS.clear()
	return problems

