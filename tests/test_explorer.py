""" Where an item dropped into the hub's page from the PC lies, among what File Explorer shows. """
# Imports
import os
from pathlib import Path

from msgspec.structs import replace

from clairechan.app.hub_link.explorer import locate
from clairechan.hub_protocol.to_runner import Dropped


# Functions
def dropped(path: Path) -> Dropped:
	""" What a browser tells of a dropped file: its name, size and date in milliseconds. """
	return Dropped(name=path.name, size=path.stat().st_size, modified=path.stat().st_mtime * 1000)


def test_a_dropped_file_is_found_selected_first_then_in_a_shown_folder(tmp_path: Path) -> None:
	selected, shown = tmp_path / "selected", tmp_path / "shown"
	selected.mkdir()
	shown.mkdir()
	(selected / "report.pdf").write_bytes(b"%PDF selected")
	(shown / "report.pdf").write_bytes(b"%PDF selected")
	os.utime(shown / "report.pdf", (0, (selected / "report.pdf").stat().st_mtime))
	item = dropped(selected / "report.pdf")
	assert locate([item], [selected / "report.pdf"], [shown]) == [str(selected / "report.pdf")]
	assert locate([item], [], [tmp_path, shown]) == [str(shown / "report.pdf")]


def test_a_file_of_another_size_or_date_or_none_shown_is_not_found(tmp_path: Path) -> None:
	(tmp_path / "notes.txt").write_text("notes")
	item = dropped(tmp_path / "notes.txt")
	assert locate([replace(item, size=99), replace(item, modified=0), replace(item, name="other.txt")], [], [tmp_path]) == ["", "", ""]
	assert locate([item], [], []) == [""]


def test_a_dropped_folder_is_found_by_its_name_and_a_name_that_leaves_its_folder_never(tmp_path: Path) -> None:
	(tmp_path / "site").mkdir()
	folder = Dropped(name="site", folder=True)
	assert locate([folder], [], [tmp_path]) == [str(tmp_path / "site")]
	assert locate([folder], [tmp_path / "site"], []) == [str(tmp_path / "site")]
	assert locate([replace(folder, name=".."), replace(folder, name="../site")], [], [tmp_path / "site"]) == ["", ""]

