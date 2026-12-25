""" The folders Claude Code trusts, recorded as `hasTrustDialogAccepted` per project in `~/.claude.json`.

Claude Code's trust dialog defaults to "No, exit", so the app never answers it: the user runs `claude` once in the folder.
"""
# Imports
import json
from collections.abc import Mapping
from pathlib import Path

import stouputils as stp
from stouputils.typing import JsonDict, is_generic_instance

# Constants
FILE: Path = Path.home() / ".claude.json"
KEY: str = "hasTrustDialogAccepted"


# Functions
def is_trusted(folder: Path) -> bool:
	""" Whether the user told Claude Code it may work in the folder. """
	return any(settings.get(KEY) for settings in matching(read().get("projects", {}), folder).values())


def prepare(config: Path | None, *folders: Path) -> None:
	""" Has Claude Code trust the folders before a session starts, and for an account of its own folder, skip its first launch
	and trust what the user trusts, as a session nobody sees would wait in those dialogs. """
	for folder in folders:
		trust(folder)
	if not config:
		return

	file = config / ".claude.json"
	before = read(file) if file.exists() else {}
	after = json.loads(json.dumps(before)) | {"hasCompletedOnboarding": True}
	for folder, settings in (read() if FILE.exists() else {}).get("projects", {}).items():
		if settings.get(KEY):
			after.setdefault("projects", {}).setdefault(folder, {})[KEY] = True
	if after != before:
		write(file, after)


def trust(folder: Path) -> None:
	""" Has Claude Code trust the folder, as `claude --bg` needs. """
	settings = read()
	projects: JsonDict = settings.setdefault("projects", {})
	keys = list(matching(projects, folder)) or [folder.as_posix()]
	if all(projects.get(key, {}).get(KEY) for key in keys):
		return

	for key in keys:
		projects.setdefault(key, {})[KEY] = True
	write(FILE, settings)


def matching(projects: JsonDict, folder: Path) -> JsonDict:
	""" The entries of `projects` for the folder, as Claude Code writes the drive letter in either case.

	>>> matching({"d:/a": {}, "D:/b": {}}, Path("D:/a"))
	{'d:/a': {}}
	"""
	return {key: settings for key, settings in projects.items() if key.lower() == folder.as_posix().lower()}


def read(path: Path | None = None) -> JsonDict:
	return json.loads((path or FILE).read_text(encoding="utf-8"))


def write(path: Path, settings: Mapping[str, object]) -> None:
	# Claude Code rewrites this file too: writing it whole never leaves it half written
	with stp.super_open(path, "w") as file:
		file.write(json.dumps(settings, indent=2))


def broken_file(settings: JsonDict) -> str | None:
	""" What the app reads of the file that it does not have, None when it has it all. """
	projects = settings.get("projects")
	if not is_generic_instance(projects, dict[str, JsonDict]):
		return "there is no projects table"
	if projects and not any(KEY in entry for entry in projects.values()):
		return f"no project has {KEY}"
	return None

