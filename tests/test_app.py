""" What the core process does around its startup: the crash of the last run and a meeting's config. """
# Imports
from pathlib import Path

import pytest

import clairechan.app.core as core_module
import clairechan.app.process as process_module
import clairechan.config


# Functions
def test_previous_crash_is_logged_once_with_its_stack(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	crash_file = tmp_path / "crash.log"
	crash = "Windows fatal exception: access violation\n"
	crash_file.write_text(f"=== start 10:00 ===\n{crash}=== start 11:00 ===\n{crash}  File windows.py, line 50\n", encoding="utf-8")
	monkeypatch.setattr(process_module, "CRASH_FILE", crash_file)
	process_module.report_previous_crash()
	assert "line 50" in caplog.text
	assert caplog.text.count("access violation") == 1
	caplog.clear()
	crash_file.write_text(f"{crash_file.read_text(encoding='utf-8')}=== start 12:00 ===\n", encoding="utf-8")
	process_module.report_previous_crash()
	assert not caplog.text


def test_a_config_that_cannot_be_read_is_answered_when_a_meeting_starts() -> None:
	clairechan.config.USER_CONFIG.parent.mkdir(parents=True)
	clairechan.config.USER_CONFIG.write_text("wake = [\n", encoding="utf-8")
	assert "TOMLDecodeError" in core_module.MEETING.start_as_configured()
	assert not core_module.MEETING.running.is_set()

