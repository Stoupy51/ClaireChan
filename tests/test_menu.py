""" Where the tray menu opens, what a click on it does, and how it closes. """
# Imports
import pytest
from PySide6.QtCore import QPoint, QRect, QSize, Qt
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from clairechan.overlay import menu as menu_module
from clairechan.overlay.avatar import Pill
from clairechan.overlay.menu import SHOW_MS, WATCH_MS, Choice, Entry, KeyPicker, Menu, Slider, option_rects, slider_track
from clairechan.voice.push_to_talk import KEYS_PER_SLOT


# Functions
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
	QTest.qWait(2 * SHOW_MS)
	assert menu.appear.currentValue() == 1.0

	QTest.keyClick(menu, Qt.Key.Key_Escape)
	assert menu.isVisible()
	QTest.qWait(2 * SHOW_MS)
	assert not menu.isVisible()
	assert closed == [True]

	menu.toggle_by(QRect(QPoint(500, 500), QSize(20, 20)))
	QTest.mouseClick(menu, Qt.MouseButton.LeftButton, pos=QPoint(-40, -40))
	QTest.qWait(2 * SHOW_MS)
	assert closed == [True, True]
	assert ran == []


def test_a_button_pressed_away_from_the_menu_closes_it_and_one_held_since_it_opened_does_not(
	app: QApplication, buttons: list[bool],
) -> None:
	menu = Menu([[Entry("Quit", "x", lambda: None)]])
	cursor = QCursor.pos()
	buttons[0] = True
	menu.toggle_by(QRect(cursor + QPoint(300, 300), QSize(20, 20)))
	QTest.qWait(3 * WATCH_MS)
	assert menu.appear.direction() == menu.appear.Direction.Forward

	buttons[0] = False
	QTest.qWait(3 * WATCH_MS)
	buttons[0] = True
	QTest.qWait(3 * WATCH_MS)
	assert menu.appear.direction() == menu.appear.Direction.Backward
	QTest.qWait(2 * SHOW_MS)
	assert not menu.isVisible()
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


def test_a_right_click_on_the_pill_asks_for_the_menu_without_dragging_it_or_opening_the_session(app: QApplication) -> None:
	pill = Pill()
	events: list[str] = []
	pill.menu_requested.connect(lambda: events.append("menu"))
	pill.clicked.connect(lambda: events.append("clicked"))
	QTest.mouseClick(pill, Qt.MouseButton.RightButton, pos=QPoint(30, 30))
	assert events == ["menu"]
	assert not pill.long_press.isActive()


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

