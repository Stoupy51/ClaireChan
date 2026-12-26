""" The folders Claude Code trusts, recorded as `hasTrustDialogAccepted` per project in `~/.claude.json`.

Claude Code's trust dialog defaults to "No, exit", so the app never answers it: the user runs `claude` once in the folder.
VS Code opens a project under a lowercase drive, `d:/repo`, which `claude --bg` started in `D:/repo` does not look up.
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
	return bool(read().get("projects", {}).get(folder.as_posix(), {}).get(KEY))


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
	if is_trusted(folder):
		return

	settings = read()
	settings.setdefault("projects", {}).setdefault(folder.as_posix(), {})[KEY] = True
	write(FILE, settings)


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

