""" A memory is judged by replaying its past error on a session that has it and one that has not. """
# Imports
import json
import subprocess
from pathlib import Path

import pytest

from clairechan.face.actions.dream import replay


# Functions
def fake_session(behaviour: dict[bool, str]):
	""" A `claude` that writes `out.txt` as the behaviour says for a session whose memory holds something or nothing. """

	def run(*arguments: str, cwd: Path, **_: object) -> subprocess.CompletedProcess[str]:
		notes = Path(json.loads(arguments[arguments.index("--settings") + 1])["autoMemoryDirectory"])
		held = bool((notes / "MEMORY.md").read_text(encoding="utf-8"))
		(cwd / "out.txt").write_text(behaviour[held], encoding="utf-8")
		return subprocess.CompletedProcess([], 0, "", "")

	return run


@pytest.fixture
def cases(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	(tmp_path / "memory").mkdir()
	(tmp_path / "memory" / "no-bare-gamemode.md").write_text("Write execute as ... run gamemode.", encoding="utf-8")
	(tmp_path / "replays").mkdir()
	(tmp_path / "replays" / "1.toml").write_text(
		"memory = 'no-bare-gamemode'\ntask = 'Write out.txt.'\nerror = '^gamemode'\n", encoding="utf-8",
	)
	monkeypatch.setattr(replay, "REPO", tmp_path)
	monkeypatch.setattr(replay, "REPLAYS", tmp_path / "replays")
	return tmp_path


@pytest.mark.parametrize(
	("without_memory", "with_memory", "expected"),
	[("gamemode adventure @a", "execute as @a run gamemode adventure @s", "works"),
		("gamemode adventure @a", "gamemode adventure @a", "ignored"),
		("execute as @a run gamemode adventure @s", "execute as @a run gamemode adventure @s", "not reproduced")],
)
def test_a_memory_works_when_the_error_goes_away_with_it_and_is_ignored_when_it_stays(
	cases: Path, monkeypatch: pytest.MonkeyPatch, without_memory: str, with_memory: str, expected: str,
) -> None:
	monkeypatch.setattr(replay, "run", fake_session({False: without_memory, True: with_memory}))

	assert replay.replay() == f"no-bare-gamemode: {expected}"


def test_no_more_than_five_cases_are_replayed_in_a_dream(cases: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	for number in range(2, 9):
		(cases / "replays" / f"{number}.toml").write_text((cases / "replays" / "1.toml").read_text(encoding="utf-8"), encoding="utf-8")
	monkeypatch.setattr(replay, "run", fake_session({False: "gamemode adventure @a", True: "ok"}))

	assert len(replay.replay().splitlines()) == replay.MAX_REPLAYS

