""" Where the tray menu opens, what a click on it does, and how it closes. """
# Imports
import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QCursor, QGuiApplication, QHelpEvent, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QToolTip
from waiting import eventually

from clairechan.claude_code import catalog
from clairechan.config import Config
from clairechan.face import menu as menu_module, tray as tray_module
from clairechan.face.menu import Menu
from clairechan.face.menu.painting import MAX_OPTIONS, option_rects, slider_track
from clairechan.face.menu.rows import Checklist, Choice, Entry, KeyPicker, Row, Slider, Submenu, Switch
from clairechan.voice.push_to_talk import KEYS_PER_SLOT


# Functions
def watched(menu: Menu, ticks: int) -> None:
	""" Lets the menu's watch of the mouse buttons tick `ticks` times. """
	seen: list[bool] = []
	menu.watch.timeout.connect(lambda: seen.append(True))
	eventually(lambda: len(seen) >= ticks, "the menu to watch the mouse buttons")


@pytest.fixture(autouse=True)
def buttons(monkeypatch: pytest.MonkeyPatch) -> list[bool]:
	""" The mouse buttons as Windows tells them, up until a test presses one. """
	down = [False]
	monkeypatch.setattr(menu_module, "mouse_down", lambda: down[0])
	return down


def test_the_menu_opens_inside_the_screen_by_its_icon_and_fades_out_on_escape_or_a_click_outside(app: QApplication) -> None:
	ran: list[str] = []
	closed: list[bool] = []
	menu = Menu([[Entry("Quit", "x", lambda: ran.append("quit"))]])
	menu.closed.connect(lambda: closed.append(True))
	area = QGuiApplication.primaryScreen().availableGeometry()
	menu.toggle_by(QRect(area.bottomRight() - QPoint(10, -4), QSize(20, 20)))
	assert area.contains(menu.box.translated(menu.pos().toPointF()).toRect())
	eventually(lambda: menu.appear.currentValue() == 1.0, "the menu to be shown")

	QTest.keyClick(menu, Qt.Key.Key_Escape)
	assert menu.isVisible()
	eventually(lambda: not menu.isVisible(), "the menu to fade out")
	assert closed == [True]

	menu.toggle_by(QRect(QPoint(500, 500), QSize(20, 20)))
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=QPoint(-40, -40))
	eventually(lambda: closed == [True, True], "the click outside to close the menu")
	assert ran == []


def test_a_button_pressed_away_from_the_menu_closes_it_and_one_held_since_it_opened_does_not(
	app: QApplication, buttons: list[bool],
) -> None:
	menu = Menu([[Entry("Quit", "x", lambda: None)]])
	cursor = QCursor.pos()
	buttons[0] = True
	menu.toggle_by(QRect(cursor + QPoint(300, 300), QSize(20, 20)))
	watched(menu, 3)
	assert menu.appear.direction() == menu.appear.Direction.Forward

	buttons[0] = False
	watched(menu, 3)
	buttons[0] = True
	eventually(lambda: menu.appear.direction() == menu.appear.Direction.Backward, "the press away from the menu to close it")
	eventually(lambda: not menu.isVisible(), "the menu to fade out")
	assert not menu.watch.isActive()

	menu.toggle_by(QRect(cursor + QPoint(300, 300), QSize(20, 20)))
	menu.toggle_by(QRect(cursor + QPoint(300, 300), QSize(20, 20)))
	assert menu.appear.direction() == menu.appear.Direction.Backward


def test_dragging_the_slider_sets_it_by_hundredths_and_a_click_on_an_entry_runs_it(app: QApplication) -> None:
	volumes: list[float] = []
	ran: list[str] = []
	slider = Slider("Volume", "v", 0.5, volumes.append)
	menu = Menu([[slider], [Entry("Quit", "x", lambda: ran.append("quit"))]])
	menu.toggle_by(QRect(QPoint(500, 500), QSize(20, 20)))
	(_, volume_row), (_, quit_row) = menu.rows
	track = slider_track(volume_row)

	QTest.mousePress(menu, Qt.MouseButton.LeftButton, pos=QPoint(round(track.left()) + 5, round(track.center().y())))
	QTest.mouseMove(menu, QPoint(round(track.right()) + 40, round(track.center().y())))
	QTest.mouseRelease(menu, Qt.MouseButton.LeftButton, pos=QPoint(round(track.right()) + 40, round(track.center().y())))
	assert volumes[-1] == 1.0
	assert all(round(volume, 2) == volume for volume in volumes)
	assert ran == []

	QTest.mouseRelease(menu, Qt.MouseButton.RightButton, pos=quit_row.center().toPoint())
	assert ran == []
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=quit_row.center().toPoint())
	assert ran == ["quit"]


def test_a_click_on_a_choice_lists_its_options_and_a_click_on_one_picks_it_while_one_elsewhere_keeps_it(
	app: QApplication,
) -> None:
	picked: list[int] = []
	choice = Choice("On click", "c", ("Conversations", "Agent usage", "Close"), 0, picked.append)
	menu = Menu([[choice], [Entry("A", "a", lambda: None), Entry("B", "b", lambda: None), Entry("C", "c", lambda: None)]])
	menu.toggle_by(QRect(QPoint(500, 500), QSize(20, 20)))
	row = menu.rows[0][1]

	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=row.center().toPoint())
	assert menu.opened == (choice, row)
	options = option_rects(row, 3)
	QTest.mouseMove(menu, options[1].center().toPoint())
	assert menu.hovered is None
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=options[2].center().toPoint())
	assert (picked, choice.index, menu.opened) == ([2], 2, None)

	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=row.center().toPoint())
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=QPoint(round(row.left()) + 4, round(options[1].center().y())))
	assert (picked, choice.index, menu.opened) == ([2], 2, None)
	assert menu.isVisible()


def test_a_shortcut_of_more_keys_than_the_relay_reads_is_refused_and_asked_for_again(
	app: QApplication, monkeypatch: pytest.MonkeyPatch,
) -> None:
	held: list[int] = []
	monkeypatch.setattr(menu_module, "keys_down", lambda: tuple(held))
	shortcuts: list[tuple[int, ...]] = []
	picker = KeyPicker("Push to talk", "k", (0x82,), shortcuts.append)
	menu = Menu([[picker]])
	menu.toggle_by(QRect(QPoint(500, 500), QSize(20, 20)))
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=menu.rows[0][1].center().toPoint())
	assert menu.recording is picker

	held[:] = range(0x41, 0x41 + KEYS_PER_SLOT + 1)
	menu.record_keys()
	held.clear()
	menu.record_keys()
	assert menu.recording is picker and menu.too_many
	assert shortcuts == [] and picker.keys == (0x82,)

	held[:] = range(0x41, 0x41 + KEYS_PER_SLOT)
	menu.record_keys()
	held.clear()
	menu.record_keys()
	assert menu.recording is None and not menu.too_many
	assert shortcuts == [tuple(range(0x41, 0x41 + KEYS_PER_SLOT))]


def test_resting_on_a_submenu_row_opens_it_beside_the_menu_and_another_row_or_escape_closes_it(app: QApplication) -> None:
	opened: list[bool] = []
	ran: list[str] = []
	language = Choice("Language", "l", ("English", "French", "German"), 0, lambda _: None)
	inner = Submenu("Voice", "v", [[Entry("Inner", "i", lambda: ran.append("inner")), language]], lambda: opened.append(True))
	menu = Menu([[Entry("Top", "t", lambda: None), inner]], hints={"Top": "What Top does."})
	area = QGuiApplication.primaryScreen().availableGeometry()
	menu.toggle_by(QRect(QPoint(area.right() - 40, area.center().y()), QSize(20, 20)))
	top_row, voice_row = (rect.center().toPoint() for _, rect in menu.rows)
	QApplication.sendEvent(menu, QHelpEvent(QEvent.Type.ToolTip, top_row, menu.mapToGlobal(top_row)))
	assert QToolTip.text() == "<qt>What Top does.</qt>"

	def hover(point: QPoint) -> None:
		""" Moves the cursor over the menu with no button down, which `QTest.mouseMove` does not tell a window. """
		local = point.toPointF()
		none = Qt.MouseButton.NoButton
		move = QMouseEvent(QEvent.Type.MouseMove, local, menu.mapToGlobal(local), none, none, Qt.KeyboardModifier.NoModifier)
		QApplication.sendEvent(menu, move)

	hover(voice_row)
	flyout = eventually(lambda: menu.flyout if menu.flyout and menu.flyout.isVisible() else None, "the submenu to open")
	assert flyout and opened == [True]
	paper = flyout.box.translated(flyout.pos().toPointF())
	assert area.contains(paper.toRect())
	assert paper.right() < menu.box.translated(menu.pos().toPointF()).left()
	assert flyout.rows[0][1].top() + flyout.y() == menu.rows[1][1].top() + menu.y()

	hover(top_row)
	eventually(lambda: menu.flyout is None, "the submenu to close")

	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=voice_row)
	QTest.keyClick(menu, Qt.Key.Key_Escape)
	assert menu.flyout is None and menu.isVisible()

	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=voice_row)
	flyout = menu.chain()[-1]
	QTest.mouseClick(flyout, Qt.MouseButton.LeftButton, pos=flyout.rows[0][1].center().toPoint())
	assert ran == ["inner"] and menu.flyout is None
	eventually(lambda: not menu.isVisible(), "the menu to fade out")


def test_a_checklist_checks_and_unchecks_its_options_in_a_list_the_wheel_scrolls(app: QApplication) -> None:
	changes: list[tuple[int, ...]] = []
	checklist = Checklist("Speakers", "s", tuple(f"Device {index}" for index in range(9)), {8}, changes.append)
	menu = Menu([[checklist]])
	menu.toggle_by(QRect(QPoint(500, 500), QSize(20, 20)))
	row = menu.rows[0][1]

	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=row.center().toPoint())
	assert menu.opened == (checklist, row) and menu.first == 9 - MAX_OPTIONS
	boxes = option_rects(row, 9, menu.list_page(), menu.first)
	assert len(boxes) == MAX_OPTIONS and menu.list_page().contains(boxes[0].united(boxes[-1]))
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=boxes[0].center().toPoint())
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=boxes[-1].center().toPoint())
	assert changes == [(3, 8), (3,)]
	assert menu.opened and checklist.shown == "Device 3"

	menu.scroll_list(-10)
	assert menu.first == 0
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=option_rects(row, 9, menu.list_page())[1].center().toPoint())
	assert changes[-1] == (1, 3) and checklist.shown == "2 chosen"
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=QPoint(round(row.left()) + 4, round(menu.box.bottom()) - 4))
	assert menu.opened is None and menu.isVisible()


def test_the_tray_menu_holds_the_settings_in_submenus_and_explains_each_of_them(
	app: QApplication, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(tray_module, "starts_with_windows", lambda: False)
	def device_names(*, speakers: bool) -> list[str]:
		return ["Dock"] if speakers else ["Microphone (RODE)", "Headset"]

	monkeypatch.setattr(tray_module, "device_names", device_names)
	monkeypatch.setattr(tray_module, "voice_styles", lambda: [(1, "Mai (Normal)"), (1431611904, "Mai (Calm)")])
	tray = tray_module.Tray(Config.load())
	catalog.refresh()  # the Agent submenu shows versions read after the tray was built
	saved: list[tuple[str, str]] = []

	def save(key: str, value: str) -> None:
		saved.append((key, value))

	tray.setting_changed.connect(save)
	menu = tray.menu
	pages = {row.label: row for row, _ in menu.rows if isinstance(row, Submenu)}
	rows: dict[str, Row] = {}
	# The rows of Tools are the groups of the tool matrix, named by its data
	for page in (page for label, page in pages.items() if label != "Tools"):
		menu.unfold(page)
		rows |= {row.label: row for row, _ in menu.chain()[-1].rows}
		menu.unfold(None)
	assert set(rows) - set(menu.hints) == set()

	agent = rows["Agent model"]
	assert isinstance(agent, Choice)
	session = (rows["Session model"], rows["Session effort"], rows["Session advisor"])
	match rows["Microphones"], session, rows["Wake gate"], rows["Pause"]:
		case (
			Checklist() as microphones, (Choice() as model, Choice() as effort, Choice() as advisor),
			Switch() as gate, Slider() as pause,
		):
			assert microphones.options == ("Microphone (RODE)", "Headset")
			microphones.changed((1,))
			assert agent.options == model.options
			assert effort.options == ("Default effort", "Low", "Medium", "High", "Extra (xhigh)", "Max")
			assert advisor.options == ("None", "Opus 5.5", "Fable 5.2")
			model.picked(model.options.index("Opus 5.5"))
			effort.picked(effort.options.index("High"))
			advisor.picked(advisor.options.index("Opus 5.5"))
			agent.picked(agent.options.index("Fable 5.2"))
			gate.toggled(not gate.on)
			pause.changed(0.0)
		case _:
			raise AssertionError(rows)
	assert saved == [
		("meeting_microphones", '["Headset"]'), ("model", '"opus"'), ("effort", '"high"'), ("advisor", '"opus"'),
		("agent_model", '"fable"'),
		("wake_gate", "true"), ("pause_s", "3.0"),
	]
	eventually(lambda: len(tray.voice_style.options) > 1, "the voice styles to be listed")
	assert tray.voice_style.options[tray.voice_style.index] == "Mai (Calm)"

