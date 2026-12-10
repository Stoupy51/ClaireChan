""" What the launcher decides before it runs the app. """
# Imports
from pathlib import Path

import pytest

from clairechan import launcher


# Functions
def test_a_role_runs_in_its_named_python_when_the_venv_has_one(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr("sys.executable", str(tmp_path / "python.exe"))
	assert launcher.role_python("Face") == str(tmp_path / "python.exe")
	(tmp_path / "Claire Face.exe").touch()
	assert launcher.role_python("Face") == str(tmp_path / "Claire Face.exe")

