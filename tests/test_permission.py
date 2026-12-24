""" The detail of a tool call waiting for the user's permission, as her bubble and the hub's devices show it. """
# Imports
from collections.abc import Iterator
from pathlib import Path

import pytest
from pc_app import ask, verdicts
from PySide6.QtCore import QPoint, QPointF, Qt
from PySide6.QtTest import QTest

from clairechan.conversations.permission import MASK, PREVIEW_CHARS, detail_of
from clairechan.face.assistant import Assistant
from clairechan.face.bubble import SCROLL_DELAY_S, options
from clairechan.face.bubble.choices import Permit
from clairechan.face.permission import view as permission_view
from clairechan.face.permission.view import bubble_markdown
from clairechan.face.windows import Windows
from clairechan.hub_protocol.events import asked_of
from clairechan.link import to_core, to_face


# Functions
@pytest.fixture
def whole_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	path = tmp_path / "permission.txt"
	monkeypatch.setattr(permission_view, "WHOLE_FILE", path)
	return path


@pytest.fixture
def wired(assistant: Assistant) -> Iterator[Assistant]:
	""" Her in her real windows, which bring a click in her bubble to what it answers. """
	windows = Windows(assistant.config)
	windows.wire(Assistant(windows.avatar, windows.pill, assistant.config))
	yield windows.assistant
	windows.tray.hide()


def box_of(assistant: Assistant, place: int) -> QPoint:
	""" Where the box of a choice of the question is on her window, once the whole question is typed, scrolled to it. """
	bubble = assistant.avatar.bubble
	bubble.revealed = 1e9
	assistant.avatar.grab()
	box = [box for box, _ in options.boxes(bubble.document, bubble.revealed)][place]
	bubble.scroll(box.bottom() - bubble.scrolled - bubble.text_area.height(), now=0.0)
	assistant.avatar.grab()
	return (box.center() + bubble.text_area.topLeft() - QPointF(0, bubble.scrolled)).toPoint()


def press(assistant: Assistant, label: str) -> None:
	""" Clicks the button `label` under her bubble's text. """
	bubble = assistant.avatar.bubble
	assistant.avatar.grab()
	box = next(box for choice, box in zip(bubble.choices, bubble.choice_boxes, strict=True) if choice.label == label)
	QTest.mouseClick(assistant.avatar, Qt.MouseButton.LeftButton, pos=box.center().toPoint())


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
	detail = asked_of("r1", "mcp__deploy__run", call).detail
	shown = str(detail) + bubble_markdown("mcp__deploy__run", call) + whole_file.read_text(encoding="utf-8")
	assert "hunter2" not in shown
	assert token not in shown
	assert f"--password={MASK}" in shown
	assert detail_of("mcp__deploy__run", call)["fields"][1]["preview"] == MASK


def test_a_button_of_her_bubble_answers_the_request_it_was_drawn_for_and_no_later_one(
	assistant: Assistant, core: list[to_core.ToCore],
) -> None:
	assistant.permissions.on_request(to_face.Permission(request=1, tool="Bash", input={"command": "ls"}, title=""))
	yes, no = assistant.avatar.bubble.choices
	assert (yes.label, no.label) == ("Yes", "No")

	# A button drawn for another request answers nothing
	assistant.permissions.on_click(0, allowed=True)
	assert assistant.asking
	assistant.permissions.on_click(1, allowed=False)
	assert not assistant.asking
	assert to_core.Verdict(request=1, allowed=False) in core
	assert not assistant.avatar.bubble.choices


def test_a_mouse_click_on_the_painted_button_picks_it(assistant: Assistant) -> None:
	assistant.permissions.on_request(to_face.Permission(request=1, tool="Bash", input={"command": "ls"}, title=""))
	picked: list[object] = []
	assistant.avatar.chosen.connect(picked.append)
	# Painting lays the buttons out
	assistant.avatar.grab()
	QTest.mouseClick(assistant.avatar, Qt.MouseButton.LeftButton, pos=assistant.avatar.bubble.choice_boxes[1].center().toPoint())
	assert picked == [Permit(request=1, allowed=False)]


def test_a_click_on_an_option_answers_the_question_and_a_double_click_not_the_next_one(
	wired: Assistant, core: list[to_core.ToCore],
) -> None:
	long = "A label that takes several lines of her bubble " * 4
	color = {"question": "Which color?", "options": [{"label": "Red"}, {"label": long}]}
	name = {"question": "Which name?", "options": [{"label": "Claire"}, {"label": "Chan"}]}
	number = ask(wired, "AskUserQuestion", {"questions": [color, name]})
	place = box_of(wired, 1)
	for step in (QTest.mouseClick, QTest.mouseDClick, QTest.mouseRelease):
		step(wired.avatar, Qt.MouseButton.LeftButton, pos=place)
		assert "Which name?" in wired.avatar.bubble.text
		wired.avatar.bubble.revealed = 1e9
		wired.avatar.grab()
	QTest.mouseClick(wired.avatar, Qt.MouseButton.LeftButton, pos=box_of(wired, 0))
	assert to_core.Verdict(request=number, allowed=True, answers={"Which color?": long, "Which name?": "Claire"}) in core


def test_the_options_of_a_question_that_takes_several_are_ticked_then_sent(wired: Assistant, core: list[to_core.ToCore]) -> None:
	checks = {"question": "Which checks?", "multiSelect": True, "options": [{"label": "Tests"}, {"label": "Docs"}, {"label": "Lint"}]}
	number = ask(wired, "AskUserQuestion", {"questions": [checks]})
	bubble = wired.avatar.bubble
	for place in (2, 1, 0, 1):
		QTest.mouseClick(wired.avatar, Qt.MouseButton.LeftButton, pos=box_of(wired, place))
		assert bubble.revealed > len(bubble.text), "a tick types the question again"
	assert "☑ Tests\n☐ Docs\n☑ Lint" in bubble.text

	# Other is dictated beside the options ticked, and Back leaves it
	QTest.mouseClick(wired.avatar, Qt.MouseButton.LeftButton, pos=box_of(wired, 3))
	assert "Which checks?" not in bubble.text
	press(wired, "Back")
	assert "☑ Tests\n☐ Docs\n☑ Lint" in bubble.text
	press(wired, "Send")
	assert to_core.Verdict(request=number, allowed=True, answers={"Which checks?": "Tests, Lint"}) in core


def test_nothing_ticked_sends_nothing_and_chat_about_this_refuses(wired: Assistant, core: list[to_core.ToCore]) -> None:
	checks = {"question": "Which checks?", "multiSelect": True, "options": [{"label": "Tests"}, {"label": "Lint"}]}
	number = ask(wired, "AskUserQuestion", {"questions": [checks]})
	press(wired, "Send")
	assert wired.asking and verdicts(core) == []
	QTest.mouseClick(wired.avatar, Qt.MouseButton.LeftButton, pos=box_of(wired, 3))
	assert verdicts(core) == [(number, False)]


@pytest.mark.usefixtures("core")
def test_a_question_stops_scrolling_under_the_pointer(wired: Assistant) -> None:
	many = {"question": "Which one?", "options": [{"label": f"Option {place}", "description": "words " * 30} for place in range(4)]}
	ask(wired, "AskUserQuestion", {"questions": [many]})
	bubble = wired.avatar.bubble
	bubble.started_at -= SCROLL_DELAY_S + 1
	wired.avatar.grab()
	QTest.mouseMove(wired.avatar, bubble.text_area.center().toPoint())
	still = bubble.scrolled
	bubble.started_at -= 5
	wired.avatar.grab()
	assert bubble.scrolled == still > 0


def test_a_question_is_asked_as_long_as_the_mouse_is_on_it_and_a_permission_is_not(
	wired: Assistant, core: list[to_core.ToCore],
) -> None:
	question = ask(wired, "AskUserQuestion", {"questions": [{"question": "Which one?", "options": [{"label": "Red"}]}]})
	wired.avatar.grab()
	assert QTest.qWaitForWindowExposed(wired.avatar)
	QTest.mouseMove(wired.avatar, wired.avatar.bubble.text_area.center().toPoint())
	wired.permissions.window.timeout.emit()
	assert wired.asking and wired.permissions.window.isActive()
	assert verdicts(core) == []

	wired.avatar.hide()
	wired.permissions.window.timeout.emit()
	assert verdicts(core) == [(question, None)]

	permission = ask(wired, "Bash", {"command": "git push"})
	assert wired.avatar.isVisible() and wired.avatar.underMouse()
	wired.permissions.window.timeout.emit()
	assert verdicts(core) == [(question, None), (permission, None)]


def test_her_bubble_asks_with_the_detail_of_the_call(assistant: Assistant) -> None:
	call: dict[str, object] = {"recipient": "Alice", "text": "Salut"}
	assistant.permissions.on_request(to_face.Permission(request=1, tool="mcp__chat__send_message", input=call, title="Discord"))
	assert assistant.avatar.expression == "please"
	bubble = assistant.avatar.bubble.text
	assert "Send message (MCP chat)" in bubble
	assert "Recipient: Alice" in bubble
	assert "Discord" in bubble

