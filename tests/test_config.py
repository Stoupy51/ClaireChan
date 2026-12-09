""" The user's config: saving a setting, and the keys of the wrong type refused with their name. """
# Imports
from pathlib import Path

import pytest

from clairechan import config
from clairechan.config import Config, save_setting


# Functions
def test_the_volume_is_set_in_the_config_whether_or_not_the_file_has_the_key(tmp_path: Path) -> None:
	file = tmp_path / "config.toml"
	file.write_text('cancel = "stop"\n', encoding="utf-8")
	save_setting("volume", "0.50", file)
	save_setting("volume", "0.25", file)
	assert file.read_text(encoding="utf-8") == 'cancel = "stop"\n\nvolume = 0.25\n'


@pytest.mark.parametrize(("line", "path"), [
	('pause_s = "long"', r"\$\.pause_s"),
	('push_to_talk = [17, "F19"]', r"\$\.push_to_talk\[1\]"),
], ids=["a word for a number", "a word in a list"])
def test_a_key_of_the_config_of_the_wrong_type_is_refused_with_its_name(
	line: str, path: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
	file = tmp_path / "config.toml"
	file.write_text(f"{line}\n", encoding="utf-8")
	monkeypatch.setattr(config, "USER_CONFIG", file)
	with pytest.raises(ValueError, match=rf"^config\.toml: .*{path}"):
		Config.load()


def test_a_config_that_does_not_load_starts_her_on_the_defaults_and_names_the_key(
	monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
	file = tmp_path / "config.toml"
	file.write_text("pause_s = 'long'\nvolume = 0.25\n", encoding="utf-8")
	monkeypatch.setattr(config, "USER_CONFIG", file)
	started, error = Config.start()
	assert "$.pause_s" in error
	assert (started.pause_s, started.volume) == (15.0, 1.0)

