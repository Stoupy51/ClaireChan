""" Where Claire shows up as screens come and go, how her mouth follows her voice, and how she is closed. """
# Imports
import ctypes
import json
from dataclasses import replace
from pathlib import Path

import numpy as np
import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, QSettings, Qt
from PySide6.QtGui import QGuiApplication, QImage, QMouseEvent, QPainter, QPixmap
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication
from waiting import eventually

import clairechan.config
from clairechan.config import Config
from clairechan.conversations import registry
from clairechan.face import reconfigure, windows as windows_module
from clairechan.face.actions.agents import service as agents
from clairechan.face.actions.desktop import presence
from clairechan.face.actions.desktop.presence import WS_CAPTION
from clairechan.face.assistant import Assistant
from clairechan.face.avatar import CROSSFADE_S, SPRITE_HEIGHT, SPRITE_TOP, Avatar
from clairechan.face.avatar.pill import Pill
from clairechan.face.bubble import TOP_MARGIN
from clairechan.face.bubble.paper import PADDING
from clairechan.face.menu.rows import KeyPicker
from clairechan.link import to_core

# Constants
WIDE: QRect = QRect(0, 0, 2560, 1400)
""" A screen roomier than the offscreen platform's, for a big bubble. """
WS_POPUP: int = 0x80000000


# Functions
def stand_in(monkeypatch: pytest.MonkeyPatch, room: list[QRect]) -> None:
	""" Has her stand on a screen whose available area is the first of `room`, which the test may replace. """
	def area(_self: Avatar) -> QRect:
		return room[0]

	monkeypatch.setattr(Avatar, "room", area)


def test_a_press_of_the_close_key_closes_her_once_and_not_while_a_shortcut_is_recorded(
	app: QApplication, monkeypatch: pytest.MonkeyPatch,
) -> None:
	down: set[int] = set()

	def held(keys: tuple[int, ...], _slot: int) -> bool:
		return bool(keys) and down >= set(keys)

	monkeypatch.setattr(windows_module, "held", held)
	config = replace(Config.load(), close_key=(0x82,))
	windows = windows_module.Windows(config)
	windows.assistant = Assistant(windows.avatar, windows.pill, config)
	closed: list[bool] = []
	windows.avatar.closed.connect(lambda: closed.append(True))

	def poll(*, pressed: bool) -> None:
		down.clear()
		down.update(config.close_key if pressed else ())
		windows.close_on_key()

	poll(pressed=True)
	poll(pressed=True)
	poll(pressed=False)
	assert closed == [True]

	windows.tray.menu.recording = KeyPicker("Close key", "x", (), lambda _: None)
	poll(pressed=True)
	assert closed == [True]
	windows.tray.hide()


class Sent:
	""" Stands for the link to the core, keeping the kinds of the messages sent. """
	def __init__(self) -> None:
		self.kinds: list[type[to_core.ToCore]] = []

	def send(self, message: to_core.ToCore) -> None:
		self.kinds.append(type(message))


def test_a_click_on_her_does_what_the_tray_picked_opening_the_session_unless_told_otherwise(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	user_config = tmp_path / "config.toml"
	user_config.write_text('click = "unknown"\n', encoding="utf-8")
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", user_config)
	monkeypatch.setattr(agents, "USAGE_LOG", tmp_path / "usage.jsonl")
	monkeypatch.setattr(registry, "FILE", tmp_path / "conversations.json")
	row = {"time": "2999-01-01T00:00:00", "agent": "a1", "description": "Lot", "session": "s1", "model": "m", "turns": 1}
	agents.USAGE_LOG.write_text(json.dumps(row | {"peak_context": 0} | dict.fromkeys(agents.KINDS, 0)), encoding="utf-8")
	sent = Sent()
	monkeypatch.setattr(windows_module, "PEER", sent)
	config = Config.load()
	windows = windows_module.Windows(config)
	windows.wire(Assistant(windows.avatar, windows.pill, config))
	windows.assistant.turn.terminal = True
	shown: list[str] = []

	def show(text: object) -> None:
		shown.append(str(text))

	windows.assistant.announced.connect(show)
	closed: list[bool] = []
	windows.avatar.closed.connect(lambda: closed.append(True))

	def click(picked: int) -> None:
		windows.tray.pick_click(picked)
		windows.pill.clicked.emit()
		eventually(lambda: shown or closed, "the click to show a report or close her")

	assert config.click == "conversations"
	windows.avatar.clicked.emit()
	assert sent.kinds == [to_core.OpenSession]

	click(1)
	assert shown.pop().startswith("Agents, last day\n")
	click(2)
	assert shown.pop().startswith("Agents by conversation, last day\n")
	click(3)
	assert (closed, shown, windows.assistant.config.click) == ([True], [], "close")
	windows.tray.hide()


@pytest.mark.parametrize(("style", "height", "fills"), [(WS_POPUP, 1.0, True), (WS_POPUP, 0.9, False), (WS_CAPTION, 1.0, False)])
def test_only_a_window_that_hides_the_whole_screen_without_a_title_bar_lets_the_clicks_through_her(
	style: int, height: float, *, fills: bool,
) -> None:
	user = ctypes.windll.user32
	width, whole = user.GetSystemMetrics(0), user.GetSystemMetrics(1)
	window = user.CreateWindowExW(0, "Static", None, ctypes.c_uint(style), 0, 0, width, round(whole * height), None, None, None, None)
	assert presence.fills_screen(window) is fills
	user.DestroyWindow(window)


def test_a_screen_unplugged_sends_her_to_the_main_one_without_forgetting_her_place(app: QApplication, tmp_path: Path) -> None:
	avatar = Avatar()
	avatar.settings = QSettings(str(tmp_path / "overlay.ini"), QSettings.Format.IniFormat)
	avatar.settings.setValue("pos", QPoint(10, 10))
	assert avatar.home() == QPoint(10, 10)

	avatar.settings.setValue("pos", QPoint(5000, 5000))
	assert QGuiApplication.primaryScreen().availableGeometry().contains(avatar.home())
	assert avatar.settings.value("pos") == QPoint(5000, 5000)


def test_her_mouth_follows_the_vowels_her_voice_says_in_a_pose_that_can_talk(app: QApplication) -> None:
	avatar = Avatar()
	avatar.set_expression("present", bubble="The tests pass.")
	vowels = ((0.0, "a"), (1.0, "i"), (2.0, "N"), (3.0, ""))
	avatar.speak(vowels)
	assert avatar.expression == "idle"
	assert avatar.bubble.text == "The tests pass."

	frames: list[str] = []
	for said in (0.5, 1.5, 2.5, 3.5):
		avatar.move_mouth(said, vowels)
		frames.append(avatar.frame)
	assert frames == ["idle_talk_wide", "idle_talk_open", "idle", "idle"]
	assert avatar.speech is None



def test_her_face_stays_opaque_while_she_changes_pose(app: QApplication) -> None:
	avatar = Avatar()
	avatar.set_expression("hello")
	canvas = QImage(avatar.size(), QImage.Format.Format_ARGB32_Premultiplied)
	canvas.fill(Qt.GlobalColor.transparent)
	painter = QPainter(canvas)
	avatar.paint_sprite(painter, now=avatar.changed_at + CROSSFADE_S / 2, breath=0)
	painter.end()

	assert canvas.pixelColor(avatar.face_center().toPoint()).alpha() >= 253


def test_she_stays_sharp_while_she_breathes(app: QApplication) -> None:
	avatar = Avatar()
	source = QPixmap(str(avatar.skin.path / "idle.png"))
	reference = source.scaledToHeight(SPRITE_HEIGHT, Qt.TransformationMode.SmoothTransformation).toImage()

	def detail(image: QImage) -> float:
		""" How much the neighbor pixels of its face differ, which blur lowers. """
		face = image.copy(image.width() // 4, image.height() // 5, image.width() // 2, image.height() // 4)
		pixels = np.frombuffer(face.convertToFormat(QImage.Format.Format_Grayscale8).constBits(), np.uint8).astype(float)
		return float(np.mean(np.diff(pixels.reshape(face.height(), -1)[:, : face.width()]) ** 2))

	for breath in (-1.0, 0.3, 1.0):
		painted = QImage(reference.size(), QImage.Format.Format_ARGB32_Premultiplied)
		painted.fill(Qt.GlobalColor.transparent)
		painter = QPainter(painted)
		painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
		painter.translate(-avatar.sprite_left, -SPRITE_TOP)
		avatar.paint_sprite(painter, now=1.0, breath=breath)
		painter.end()

		assert detail(painted) > 0.9 * detail(reference), breath


def test_the_buttons_of_her_bubble_close_or_hide_her_and_a_click_elsewhere_opens_the_session(app: QApplication) -> None:
	avatar = Avatar()
	avatar.set_expression("present", bubble="The tests pass.")
	image = QImage(500, 500, QImage.Format.Format_ARGB32)
	painter = QPainter(image)
	avatar.bubble.paint(painter, now=1.0, bottom=250)
	painter.end()
	events: list[str] = []
	avatar.closed.connect(lambda: events.append("closed"))
	avatar.hidden.connect(lambda: events.append("hidden"))
	avatar.clicked.connect(lambda: events.append("clicked"))

	def click(point: QPointF) -> None:
		left, none, no_keys = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
		avatar.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, point, point, left, left, no_keys))
		avatar.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, point, point, left, none, no_keys))

	click(avatar.bubble.buttons["close"].center() * avatar.text_zoom)
	click(avatar.bubble.buttons["hide"].center() * avatar.text_zoom)
	click(QPointF(avatar.width() - 5, avatar.height() - 5))
	assert events == ["closed", "hidden", "clicked"]


def test_a_pill_dragged_after_a_long_press_keeps_its_own_place_and_a_short_press_clicks(app: QApplication, tmp_path: Path) -> None:
	pill = Pill()
	pill.settings = QSettings(str(tmp_path / "overlay.ini"), QSettings.Format.IniFormat)
	clicks: list[str] = []
	pill.clicked.connect(lambda: clicks.append("clicked"))
	pill.move(100, 100)
	left, none, no_keys = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier

	def mouse(kind: QEvent.Type, point: QPoint, button: Qt.MouseButton) -> QMouseEvent:
		return QMouseEvent(kind, QPointF(point), QPointF(point), left, button, no_keys)

	pill.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, QPoint(110, 110), left))
	pill.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, QPoint(110, 110), none))
	assert clicks == ["clicked"]
	assert pill.settings.value("pill_pos") is None

	pill.mousePressEvent(mouse(QEvent.Type.MouseButtonPress, QPoint(110, 110), left))
	pill.long_press.stop()
	pill.start_drag()
	pill.mouseMoveEvent(mouse(QEvent.Type.MouseMove, QPoint(310, 210), left))
	pill.mouseReleaseEvent(mouse(QEvent.Type.MouseButtonRelease, QPoint(310, 210), none))
	assert clicks == ["clicked"]
	corner = QPoint(300, 200) + QPoint(pill.width(), pill.height())
	assert pill.settings.value("pill_pos") == corner

	pill.show_at(QPoint(50, 50))
	assert pill.pos() == QPoint(300, 200)


def test_she_stays_under_the_cursor_when_a_bubble_appears_while_she_is_dragged(app: QApplication, tmp_path: Path) -> None:
	avatar = Avatar()
	avatar.settings = QSettings(str(tmp_path / "overlay.ini"), QSettings.Format.IniFormat)
	avatar.settings.setValue("pos", QPoint(10, 10))
	avatar.show()
	avatar.move(300, 200)
	avatar.start_drag()
	assert avatar.home() == QPoint(300, 200)

	avatar.stop_drag()
	assert avatar.home() == QPoint(10, 10)


def test_a_right_click_on_the_pill_asks_for_the_menu_without_dragging_it_or_opening_the_session(app: QApplication) -> None:
	pill = Pill()
	events: list[str] = []
	pill.menu_requested.connect(lambda: events.append("menu"))
	pill.clicked.connect(lambda: events.append("clicked"))
	QTest.mouseClick(pill, Qt.MouseButton.RightButton, pos=QPoint(30, 30))
	assert events == ["menu"]
	assert not pill.long_press.isActive()

def test_the_tray_sliders_and_the_config_resize_her_bubble(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
	stand_in(monkeypatch, [WIDE])
	config = Config.load()
	windows = windows_module.Windows(config)
	windows.wire(Assistant(windows.avatar, windows.pill, config))

	windows.tray.pick_height(1.0)
	windows.tray.pick_width(0.0)
	assert (windows.avatar.bubble.width, windows.avatar.bubble.text_height) == (300, 800)
	assert (windows.assistant.config.bubble_width, windows.assistant.config.bubble_height) == (300, 800)

	reconfigure.apply(windows.assistant, replace(windows.assistant.config, bubble_width=500), ["bubble_width"])
	assert (windows.avatar.bubble.width, windows.avatar.bubble.text_height) == (500, 800)

	windows.tray.pick_height(0.0)
	assert (windows.assistant.config.bubble_width, windows.assistant.config.bubble_height) == (500, 120)
	windows.tray.hide()


def test_her_face_stays_put_whatever_bubbles_come_and_go_and_a_tall_one_grows_upward(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	stand_in(monkeypatch, [WIDE])
	avatar = Avatar()
	assert Path(avatar.settings.fileName()).is_relative_to(tmp_path)
	avatar.settings.setValue("pos", QPoint(1900, 1400) - QPoint(avatar.width(), avatar.height()))

	def face() -> QPointF:
		return QPointF(avatar.home()) + QPointF(0, avatar.headroom) + avatar.face_center() * avatar.zoom

	def corner() -> QPoint:
		return avatar.home() + QPoint(avatar.width(), avatar.height())

	start, start_corner = face(), corner()
	for width, height in ((800, 600), (300, 120), (1000, 800), (400, 210), (800, 600)):
		avatar.set_bubble_size(width, height)
		for words in (3, 40, 400):
			avatar.set_expression("present", bubble="Je préfère ne pas enquêter. " * words)
			avatar.bubble.revealed = 1e9
			image = QImage(avatar.size(), QImage.Format.Format_ARGB32)
			image.fill(0)
			avatar.render(image)
			box_bottom = avatar.text_zoom * (avatar.bubble.text_area.bottom() + PADDING)
			assert (face(), corner()) == (start, start_corner)
			assert avatar.bubble.text_area.top() >= TOP_MARGIN
			assert box_bottom <= avatar.headroom + avatar.bubble_floor(avatar.zoom, avatar.text_zoom) + 1


def test_her_bubble_shrinks_to_fit_a_smaller_screen_and_grows_back_once_she_is_dropped_on_a_bigger_one(
	app: QApplication, monkeypatch: pytest.MonkeyPatch,
) -> None:
	room = [QRect(0, 0, 1707, 912)]
	stand_in(monkeypatch, room)
	avatar = Avatar()
	avatar.settings.setValue("pos", QPoint(1707, 912) - QPoint(avatar.width(), avatar.height()))
	avatar.set_bubble_size(1000, 800)
	assert avatar.bubble_size == (1000, 800)
	assert avatar.width() <= 1707
	assert avatar.height() <= 912
	assert avatar.bubble.text_height < 800
	assert avatar.settings.value("pos") + QPoint(avatar.width(), avatar.height()) == QPoint(1707, 912)

	room[0] = QRect(0, 0, 2560, 1400)
	avatar.show()
	avatar.start_drag()
	avatar.move(100, 100)
	dropped = QPoint(100 + avatar.width(), 100 + avatar.height())
	point = QPointF(10, 10)
	left, none, no_keys = Qt.MouseButton.LeftButton, Qt.MouseButton.NoButton, Qt.KeyboardModifier.NoModifier
	avatar.mouseReleaseEvent(QMouseEvent(QEvent.Type.MouseButtonRelease, point, point, left, none, no_keys))
	assert (avatar.bubble.width, avatar.bubble.text_height) == (1000, 800)
	assert avatar.settings.value("pos") + QPoint(avatar.width(), avatar.height()) == dropped
	avatar.hide()


def test_sending_her_to_another_screen_fits_her_bubble_to_it(app: QApplication, monkeypatch: pytest.MonkeyPatch) -> None:
	room = [QRect(0, 0, 1280, 720)]
	stand_in(monkeypatch, room)
	avatar = Avatar(bubble_width=1000, bubble_height=800)
	assert avatar.bubble.text_height < 800

	room[0] = WIDE
	avatar.move_to_screen(1)
	assert (avatar.bubble.width, avatar.bubble.text_height) == (1000, 800)
	area = QGuiApplication.screens()[0].availableGeometry()
	assert avatar.settings.value("pos") == QPoint(area.right() - avatar.width(), area.bottom() - avatar.height())


def test_a_bubble_size_out_of_range_in_the_config_is_brought_back_within_bounds(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	user_config = tmp_path / "config.toml"
	user_config.write_text("bubble_width = 0\nbubble_height = -100\n", encoding="utf-8")
	monkeypatch.setattr(clairechan.config, "USER_CONFIG", user_config)
	config = Config.load()
	assert (config.bubble_width, config.bubble_height) == (200, 60)

	avatar = Avatar(bubble_width=config.bubble_width, bubble_height=config.bubble_height)
	avatar.set_expression("present", bubble="Je préfère ne pas enquêter sur cette personne. " * 12)
	avatar.bubble.revealed = 1e9
	image = QImage(avatar.size(), QImage.Format.Format_ARGB32)
	image.fill(0)
	avatar.render(image)
	assert avatar.bubble.text_area.width() > 100
	assert avatar.bubble.text_area.height() > 50

