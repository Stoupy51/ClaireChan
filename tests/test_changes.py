""" The changes to the app's code, and which of its two processes they reach. """
# Imports
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from clairechan.app import changes
from clairechan.app.changes import Changes, reach_this_process


# Functions
def test_a_change_is_seen_until_applied_and_reaches_a_process_only_through_a_module_it_loaded(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(changes, "PACKAGE", tmp_path)
	monkeypatch.setattr(changes, "CONTENT", tmp_path / "content")
	monkeypatch.setattr(changes, "USER_MODULES", tmp_path / "user")
	(tmp_path / "kept.py").write_text("A = 1", encoding="utf-8")
	(tmp_path / "gone.py").write_text("B = 1", encoding="utf-8")
	loaded = Changes()
	assert loaded.edited() == []

	(tmp_path / "kept.py").write_text("A = 2", encoding="utf-8")
	(tmp_path / "gone.py").unlink()
	(tmp_path / "new.py").write_text("", encoding="utf-8")
	assert [Path(path).name for path in loaded.edited()] == ["gone.py", "kept.py", "new.py"]
	assert not reach_this_process(loaded.edited())
	assert reach_this_process([str(changes.__file__)])

	loaded.applied()
	assert loaded.edited() == []
	(tmp_path / "user" / "skins" / "mine").mkdir(parents=True)
	(tmp_path / "user" / "skins" / "mine" / "idle.png").write_bytes(b"png")
	assert [Path(path).name for path in loaded.edited()] == ["idle.png"]
	assert changes.in_repository(loaded.edited()) == []


@pytest.mark.skipif(sys.platform != "win32", reason="COM's thread mode exists only on Windows")
def test_the_core_imports_in_a_fresh_process_as_the_launcher_starts_it() -> None:
	""" An audio library imported before `voice.mixer` sets COM's thread mode first, and the app then fails to start. """
	# The launcher never runs in the development mode, whose debug allocator stops CTranslate2's Python at its exit
	plain = os.environ | {"PYTHONDEVMODE": ""}
	core = [sys.executable, "-c", "import clairechan.app.process"]
	started = subprocess.run(core, capture_output=True, text=True, check=False, env=plain)
	assert started.returncode == 0, started.stderr[-2000:]


def test_a_change_under_face_restarts_her_face_alone_and_one_elsewhere_the_app() -> None:
	""" The core, once loaded as `python -m clairechan.app` loads it, has no module of `face/`, and has `config.py`. """
	plain = os.environ | {"PYTHONDEVMODE": ""}
	probe = "\n".join((
		"import json",
		"import clairechan.app.process",
		"from clairechan.app.changes import PACKAGE, reach_this_process",
		"face = sorted(str(path) for path in (PACKAGE / 'face').rglob('*.py'))",
		"reached = [path for path in face if reach_this_process([path])]",
		"print(json.dumps({'face': face, 'reached': reached, 'config': reach_this_process([str(PACKAGE / 'config.py')])}))",
	))
	run = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, check=False, env=plain)
	assert run.returncode == 0, run.stderr[-2000:]
	result = json.loads(run.stdout.splitlines()[-1])
	assert result["face"]
	assert result["reached"] == []
	assert result["config"]

