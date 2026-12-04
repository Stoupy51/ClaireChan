""" Data folders found by kind and id, the user's winning over a package's and the built-in ones, and broken ones skipped. """
# Imports
import subprocess
import sys
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

from clairechan import modules, updater
from clairechan.config import ROOT
from clairechan.modules import find, folders, located, told


# Functions
def skin(root: Path, id: str, manifest: str = 'format = 1\nname = "A skin"\n') -> Path:
	folder = root / "skins" / id
	folder.mkdir(parents=True)
	(folder / "skin.toml").write_text(manifest, encoding="utf-8")
	return folder


@pytest.fixture
def roots(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, Path, Path]:
	""" A user folder, a package shipping content through an entry point, and the built-in content, all empty. """
	user, package, built_in = tmp_path / "user", tmp_path / "package", tmp_path / "built_in"
	for folder in (user, package, built_in):
		folder.mkdir()
	monkeypatch.setattr(modules, "USER_MODULES", user)
	monkeypatch.setattr(modules, "BUILT_IN", built_in)
	content = SimpleNamespace(__path__=[str(package)])
	entry = SimpleNamespace(name="extra", value="extra.content", load=lambda: content)
	def entry_points(*, group: str) -> list[SimpleNamespace]:
		return [entry] if group == modules.CONTENT_GROUP else []

	monkeypatch.setattr(modules, "entry_points", entry_points)
	told()
	return user, package, built_in


def test_the_users_folder_wins_over_a_packages_which_wins_over_the_built_in_one(roots: tuple[Path, Path, Path]) -> None:
	user, package, built_in = roots
	skin(built_in, "claire")
	skin(built_in, "plain")
	skin(package, "claire")
	skin(package, "extra")
	skin(user, "claire")
	found = folders("skins")
	assert {id: folder.source for id, folder in found.items()} == {"claire": "user", "extra": "extra", "plain": "built-in"}
	assert found["claire"].path == user / "skins" / "claire"
	assert located("skins", "extra") == package / "skins" / "extra"
	assert find("skins", "missing") is None
	assert located("skins", "missing") == built_in / "skins" / "missing"
	assert told() == []


def test_a_broken_folder_leaves_its_place_to_the_next_one_and_is_told_once(roots: tuple[Path, Path, Path]) -> None:
	user, package, built_in = roots
	skin(built_in, "claire")
	skin(package, "claire", "format = 2\n")
	skin(user, "claire", "format = [\n")
	skin(user, "nameless", 'name = "No format"\n')
	claire = find("skins", "claire")
	assert claire is not None and claire == folders("skins")["claire"] and claire.source == "built-in"
	assert "nameless" not in folders("skins")
	problems = " | ".join(told())
	assert problems.count("The skin") == 3
	assert "claire (extra) is of format 2, which needs a newer ClaireChan" in problems
	assert "claire (user) has no readable skin.toml" in problems
	assert "nameless (user) gives no format number" in problems
	assert told() == []


def test_a_package_whose_content_does_not_load_is_skipped_and_told(
	roots: tuple[Path, Path, Path], monkeypatch: pytest.MonkeyPatch,
) -> None:
	_, _, built_in = roots
	skin(built_in, "claire")

	def broken() -> object:
		raise ImportError("no module named extra")

	entry = SimpleNamespace(name="extra", value="extra.content", load=broken)
	def entry_points(*, group: str) -> list[SimpleNamespace]:
		return [entry] if group == modules.CONTENT_GROUP else []

	monkeypatch.setattr(modules, "entry_points", entry_points)
	assert list(folders("skins")) == ["claire"]
	assert told() == ["The module extra (extra.content) does not load: ImportError: no module named extra"]


def test_the_built_in_skin_reads_and_ships_in_the_wheel(tmp_path: Path) -> None:
	told()
	claire = modules.find("skins", "claire")
	assert claire is not None and claire.manifest["license"]
	assert (claire.path / "idle.png").exists()
	subprocess.run(
		["uv", "build", "--wheel", "--out-dir", str(tmp_path)], cwd=ROOT, check=True, capture_output=True,
		creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
	)
	names = zipfile.ZipFile(next(tmp_path.glob("*.whl"))).namelist()
	assert "clairechan/content/skins/claire/idle.png" in names
	assert "clairechan/content/skins/claire/skin.toml" in names
	assert "clairechan/content/claire.ico" in names


def test_an_app_installed_as_a_package_follows_no_branch(tmp_path: Path) -> None:
	assert not updater.update(tmp_path, "main", (sys.executable, "-c", "raise SystemExit(1)"))

