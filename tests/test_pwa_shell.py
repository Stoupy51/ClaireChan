""" The service worker the hub writes: the files it keeps are what static/ holds, and its version follows their content. """
# Imports
import json
import re
import shutil
from pathlib import Path

import pytest

from clairechan.hub import appearance


# Functions
def written(text: str) -> tuple[str, list[str]]:
	""" The version and the files on the first line of the service worker. """
	match = re.match(r'const SHELL = "(claire-[0-9a-f]{12})"; const FILES = (\[.*\]);\n', text)
	assert match, text.splitlines()[0]
	return match[1], json.loads(match[2])


def test_the_service_worker_keeps_every_module_and_asset_static_holds() -> None:
	_version, files = written(appearance.service_worker())
	loaded = {f"/static/{path.relative_to(appearance.STATIC).as_posix()}" for path in appearance.STATIC.rglob("*") if path.is_file()}
	assert set(files) - {"/", "/manifest.webmanifest", "/face.png", "/favicon.ico"} == loaded - {
		"/static/sw.js", "/static/bricolage-OFL.txt", "/static/index.html", "/static/manifest.webmanifest",
	}
	assert "/static/js/main.js" in files


def test_a_changed_module_gives_a_new_version_and_the_same_content_the_same(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	shutil.copytree(appearance.STATIC, tmp_path / "static")
	monkeypatch.setattr(appearance, "STATIC", tmp_path / "static")
	module = tmp_path / "static" / "js" / "state.js"
	original = module.read_bytes()
	first = written(appearance.service_worker())[0]
	assert written(appearance.service_worker())[0] == first

	module.write_bytes(original + b"// A change\n")
	changed = written(appearance.service_worker())[0]
	assert changed != first

	module.write_bytes(original)
	assert written(appearance.service_worker())[0] == first

