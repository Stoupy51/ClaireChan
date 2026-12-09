""" Saving a setting in the user's config. """
# Imports
from pathlib import Path

from clairechan.config import save_setting


# Functions
def test_the_volume_is_set_in_the_config_whether_or_not_the_file_has_the_key(tmp_path: Path) -> None:
	config = tmp_path / "config.toml"
	config.write_text('cancel = "stop"\n', encoding="utf-8")
	save_setting("volume", "0.50", config)
	save_setting("volume", "0.25", config)
	assert config.read_text(encoding="utf-8") == 'cancel = "stop"\n\nvolume = 0.25\n'

