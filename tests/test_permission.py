""" The detail of a tool call waiting for the user's permission, as her bubble and the hub's devices show it. """
# Imports
from concurrent.futures import Future
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

import clairechan.config
from clairechan.agents.events import asked_of
from clairechan.agents.permission import MASK, PREVIEW_CHARS, detail_of
from clairechan.assistant import Assistant
from clairechan.config import DEFAULTS, Config
from clairechan.overlay import avatar as avatar_module
from clairechan.overlay.avatar import Avatar, Pill
from clairechan.services import permission_view
from clairechan.services.permission_view import bubble_markdown


# Functions
def mute(*_notes: float) -> None:
	""" Stands in for the chimes, which would ring on the speakers during the tests. """


@pytest.fixture
def whole_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	path = tmp_path / "permission.txt"
	monkeypatch.setattr(permission_view, "WHOLE_FILE", path)
	return path


# Tests
def test_an_mcp_tool_is_named_readably_with_its_server_and_its_main_arguments_first() -> None:
	call = {"text": "On se voit à 20 h ?", "silent": False, "recipient": "Alice"}
	detail = detail_of("mcp__chat__send_message", call)
	assert (detail["tool"], detail["server"]) == ("Send message", "chat")
	assert [(field["label"], field["preview"]) for field in detail["fields"]] == [
		("Recipient", "Alice"), ("Text", "On se voit à 20 h ?"), ("Silent", "false"),
	]
	assert bubble_markdown("mcp__chat__send_message", call).startswith("**Send message** (MCP chat)\n\n**Recipient**: Alice")


def test_a_bash_command_shows_its_description_and_its_command_as_code() -> None:
	call = {"command": "git push origin dev", "description": "Push dev", "timeout": 60000}
	detail = detail_of("Bash", call)
	assert (detail["tool"], detail["server"], detail["subtitle"]) == ("Run a command", "", "Push dev")
	assert [field["key"] for field in detail["fields"]] == ["command"]
	assert detail["fields"][0]["code"]
	assert bubble_markdown("Bash", call) == "**Run a command**\n\n*Push dev*\n\n**Command**\n```\ngit push origin dev\n```"


def test_a_long_argument_is_cut_and_its_whole_text_reached_by_a_link(whole_file: Path) -> None:
	text = "Bonjour " * 200
	field = detail_of("mcp__chat__send_message", {"recipient": "Alice", "text": text})["fields"][1]
	assert len(field["preview"]) == PREVIEW_CHARS
	assert field["preview"].endswith("...")
	assert field["full"] == text

	shown = bubble_markdown("mcp__chat__send_message", {"recipient": "Alice", "text": text})
	assert f"]({whole_file.as_uri()})" in shown
	assert text in whole_file.read_text(encoding="utf-8")


def test_a_secret_is_masked_by_its_name_and_by_its_look_everywhere_it_is_shown(whole_file: Path) -> None:
	token = "ghp_" + "a1B2c3D4e5" * 4
	call = {"api_key": "hunter2", "command": f"curl https://x.io --password=hunter2 -H 'X: {token}' " + "y" * 300}
	detail = asked_of("r1", "mcp__deploy__run", call)["detail"]
	shown = str(detail) + bubble_markdown("mcp__deploy__run", call) + whole_file.read_text(encoding="utf-8")
	assert "hunter2" not in shown
	assert token not in shown
	assert f"--password={MASK}" in shown
	assert detail_of("mcp__deploy__run", call)["fields"][1]["preview"] == MASK


def test_her_bubble_asks_with_the_detail_of_the_call(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(avatar_module, "chime", mute)
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", DEFAULTS)
	assistant = Assistant(Avatar(), Pill(), Config.load())
	assistant.on_permission_request("mcp__chat__send_message", {"recipient": "Alice", "text": "Salut"}, "Discord", Future())
	assert assistant.avatar.expression == "please"
	bubble = assistant.avatar.bubble.text
	assert "Send message (MCP chat)" in bubble
	assert "Recipient: Alice" in bubble
	assert "Discord" in bubble

