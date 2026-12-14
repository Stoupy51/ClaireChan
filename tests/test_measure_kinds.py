""" The dream measures a model's tasks by the kind of project they were done in. """
# Imports
from pathlib import Path

import pytest

from clairechan.face.actions.dream import memory
from clairechan.face.actions.dream.kinds import MIN_TASKS, by_kind, by_kind_table
from clairechan.face.actions.dream.measures import CLAUDE, Session, Span, Tokens


# Functions
@pytest.fixture
def python_project(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	hooks = tmp_path / "hooks"
	hooks.mkdir()
	(hooks / "project_memory.py").write_text(
		"def project_tags(start):\n\treturn {'python'} if (start / 'pyproject.toml').is_file() else set()\n", encoding="utf-8",
	)
	monkeypatch.setattr(memory, "HOOKS", hooks)
	memory.hook.cache_clear()
	project = tmp_path / "project"
	project.mkdir()
	(project / "pyproject.toml").write_text("", encoding="utf-8")
	return project


def session(cwd: Path, name: str, tasks: int) -> Session:
	spans = [Span("T", "claude-sonnet-5-5", task=True, replies=1, tokens=Tokens(read=100)) for _ in range(tasks)]
	return Session(CLAUDE, name, "", spans, str(cwd))


def test_a_model_is_measured_per_kind_of_project_and_a_kind_with_too_few_tasks_says_so(python_project: Path, tmp_path: Path) -> None:
	cells = by_kind([session(python_project, "a", MIN_TASKS), session(tmp_path, "b", 2)], assistant="her")

	assert {(cell.kind, cell.tasks) for cell in cells} == {("python", MIN_TASKS), ("other", 2)}
	lines = by_kind_table(cells)
	assert f"| {CLAUDE} claude-sonnet-5-5 | python | 100 (10) | 0 (0) |" in lines
	assert f"| {CLAUDE} claude-sonnet-5-5 | other | too few tasks (2) | too few tasks (2) |" in lines

