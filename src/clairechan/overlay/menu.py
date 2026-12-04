""" The menu of her tray icon, on the warm paper of her bubble, which slides out by the icon and fades away once a row is picked. """
# Imports
import ctypes
from collections.abc import Callable
from dataclasses import dataclass
from typing import override

import stouputils as stp
from PySide6.QtCore import (
	QAbstractAnimation,
	QEasingCurve,
	QEvent,
	QPoint,
	QPointF,
	QRect,
	QRectF,
	Qt,
	QTimer,
	QVariantAnimation,
	Signal,
)
from PySide6.QtGui import (
	QCloseEvent,
	QColor,
	QCursor,
	QFont,
	QGuiApplication,
	QHideEvent,
	QKeyEvent,
	QLinearGradient,
	QMouseEvent,
	QPainter,
	QPainterPath,
	QPaintEvent,
	QPen,
	QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from clairechan.overlay.bubble import BUTTON_RADIUS, GOLD, INK, paint_button, paint_paper, paint_shadow, paint_tag, paint_twinkles
from clairechan.overlay.effects import ACCENT
from clairechan.voice.push_to_talk import KEYS_PER_SLOT, POLL_S, keys_down, shortcut_name

# Constants
WIDTH: float = 270.0
MARGIN: float = 22.0
""" Room around the paper for its shadow, its name tag and its slide. """
TOP: float = 18.0
""" Room under the name tag straddling the top edge. """
ROW: float = 34.0
OPTION: float = 26.0
""" Height of an option in the list of an open `Choice`. """
OPTIONS_WIDTH: float = 160.0
MAX_OPTIONS: int = 6
""" Options an open list shows at once, the mouse wheel scrolling through the others. """
SHOWN_WIDTH: float = 100.0
""" Widest the value at the right end of a row gets, cut with an ellipsis beyond, so that it never covers the label. """
GAP: float = 11.0
""" Height between two sections, a thin line running across it. """
SHOW_MS: int = 170
SLIDE_PX: float = 10.0
""" How far the menu slides in from the icon it opens by. """
HOVER_MS: int = 120
ICONS: str = "Segoe MDL2 Assets"
MUTED: QColor = QColor(INK.red(), INK.green(), INK.blue(), 150)
TRACK_LEFT: float = 132.0
""" Where the slider's track starts, from the left of its row, past its icon and label. """
VOLUME_STEP: float = 0.05
""" Share of the slider one notch of the mouse wheel moves. """
WATCH_MS: int = 30
""" How often the mouse buttons are read while the menu is up, to close it on a click anywhere else. """
MOUSE_BUTTONS: tuple[int, ...] = (0x01, 0x02, 0x04)
""" The virtual keys of the left, right and middle mouse buttons. """
ESCAPE: tuple[int, ...] = (0x1B,)
""" Pressed alone while a shortcut is recorded, it keeps the shortcut it had. """
ERASERS: tuple[tuple[int, ...], ...] = ((0x08,), (0x2E,))
""" Backspace or Delete pressed alone while a shortcut is recorded, which removes it. """
CHEVRON_DOWN: str = "\ue70d"
CHEVRON_RIGHT: str = "\ue76c"
BACK: str = "\ue72b"
CHECKED: str = "\ue73e"


# Classes
@dataclass(frozen=True)
class Entry:
	""" A row that does something, the menu closing as it does. """
	label: str
	glyph: str
	""" Its icon, a character of the Segoe MDL2 Assets font. """
	run: Callable[[], None]


@dataclass
class Slider:
	""" A row with a slider, whose `value`, from 0 to 1, the menu moves as it is dragged: by hundredths, or across `steps`. """
	label: str
	glyph: str
	value: float
	changed: Callable[[float], None]
	steps: tuple[str, ...] = ()
	""" Texts the track is divided into, the first at its left end and the last at its right end. Empty for a percentage. """

	@property
	def step(self) -> float:
		return 1 / (len(self.steps) - 1) if self.steps else VOLUME_STEP

	@property
	def shown(self) -> str:
		return self.steps[round(self.value / self.step)] if self.steps else f"{self.value:.0%}"

	def snap(self, value: float) -> float:
		""" `value` limited to the track and moved to the nearest hundredth, or step.

		>>> Slider("Frame rate", "", 0.0, print, ("VSync", "60", "1000")).snap(0.4)
		0.5
		"""
		return round(min(1.0, max(0.0, value)) / self.step) * self.step if self.steps else round(100 * min(1.0, max(0.0, value))) / 100


@dataclass
class Switch:
	""" A row with a switch, which the menu flips on a click. """
	label: str
	glyph: str
	on: bool
	toggled: Callable[[bool], None]


@dataclass
class KeyPicker:
	""" A row showing a keyboard shortcut, which a click records again from the keys held together next, once they are released.

	More than `KEYS_PER_SLOT` keys are refused, as the key relay reads no more, and the row asks for the keys again.
	"""
	label: str
	glyph: str
	keys: tuple[int, ...]
	changed: Callable[[tuple[int, ...]], None]


@dataclass
class Choice:
	""" A row showing the one of its `options` at `index`, which a click lists under it for another click to pick one. """
	label: str
	glyph: str
	options: tuple[str, ...]
	index: int
	picked: Callable[[int], None]


@dataclass
class Checklist:
	""" A row showing which of its `options` are `chosen`, which a click lists under it, each further click on one
	checking or unchecking it, until a click anywhere else closes the list. """
	label: str
	glyph: str
	options: tuple[str, ...]
	chosen: set[int]
	changed: Callable[[tuple[int, ...]], None]
	none: str = "Default"
	""" What the row shows while nothing is chosen. """

	@property
	def shown(self) -> str:
		""" The option chosen, or how many are.

		>>> Checklist("Speakers", "", ("Headset", "Screen"), set(), print).shown
		'Default'
		>>> Checklist("Speakers", "", ("Headset", "Screen"), {1}, print).shown
		'Screen'
		>>> Checklist("Speakers", "", ("Headset", "Screen"), {0, 1}, print).shown
		'2 chosen'
		"""
		if len(self.chosen) == 1:
			return self.options[next(iter(self.chosen))]
		return f"{len(self.chosen)} chosen" if self.chosen else self.none


@dataclass
class Submenu:
	""" A row that shows its own `sections` in the menu's place, under a row leading back. """
	label: str
	glyph: str
	sections: list[list[Row]]
	opening: Callable[[], None] | None = None
	""" Called before its rows show, to bring what they show up to date. """


@dataclass(frozen=True)
class Back:
	""" The first row of a submenu, naming it, which leads back to the rows it was opened from. """
	label: str
	glyph: str = BACK


type Row = Entry | Slider | Switch | KeyPicker | Choice | Checklist | Submenu | Back
type Listed = Choice | Checklist
""" A row whose click lists options under it. """


@stp.inheritable
class Menu(QWidget):
	""" A window of rows in sections, above her own, which closes on its cross, on Escape, and on a click anywhere else.

	It is no Qt popup: Qt closes a popup when the app loses the focus, which an app opened from its tray icon never had.
	"""
	closed = Signal()
	""" The menu faded out. """

	def __init__(self, sections: list[list[Row]]) -> None:
		flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
		super().__init__(None, flags | Qt.WindowType.NoDropShadowWindowHint)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
		self.setMouseTracking(True)
		self.sections = sections
		self.path: list[Submenu] = []
		""" The submenus opened from the first rows down to the ones shown, empty while those first rows show. """
		self.rows: list[tuple[Row, QRectF]] = []
		self.lines: list[float] = []
		""" Heights of the lines between sections. """
		self.box = QRectF()
		self.cross = QPointF()
		""" The center of its close button, straddling the top edge as her bubble's does. """
		self.anchor = QRect()
		self.area = QRect()
		""" The icon the menu opened by, and the free part of its screen, where the menu goes again as a submenu resizes it. """
		self.lay_out()
		self.rise = 1.0
		""" Which way the menu slides in: 1 up out of an icon below it, -1 down out of one above it. """
		self.hovered: int | None = None
		self.sliding: tuple[Slider, QRectF] | None = None
		""" The slider being dragged, with its row. """
		self.highlight = QRectF()
		""" Where the hover's tint is drawn, gliding from row to row, empty while no row is hovered. """
		self.flipped: Switch | None = None
		self.opened: tuple[Listed, QRectF] | None = None
		""" The choice or checklist whose options are listed, with its row. """
		self.first = 0
		""" The first option the open list shows, past those the mouse wheel scrolled away. """
		self.pressed = False
		""" Whether the button went down on the menu, so that the release of the right click that opened it picks nothing. """
		self.mouse_was_down = False
		self.watch = QTimer(self, interval=WATCH_MS)
		self.watch.timeout.connect(self.watch_mouse)
		self.recording: KeyPicker | None = None
		self.recorded: set[int] = set()
		""" Every key held since the recording started, whatever the window with the focus. """
		self.too_many = False
		""" Whether the keys last released were more than a shortcut may hold, which the recording row tells. """
		self.listen = QTimer(self, interval=round(POLL_S * 1000))
		self.listen.timeout.connect(self.record_keys)

		self.appear = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=SHOW_MS)
		self.appear.setEasingCurve(QEasingCurve.Type.OutCubic)
		self.appear.valueChanged.connect(self.update)
		self.appear.finished.connect(self.hide_if_faded)
		self.glide = QVariantAnimation(self, duration=HOVER_MS)
		self.glide.setEasingCurve(QEasingCurve.Type.OutCubic)
		self.glide.valueChanged.connect(self.on_glide)
		self.flip = QVariantAnimation(self, startValue=0.0, endValue=1.0, duration=HOVER_MS)
		""" The knob of `flipped` sliding to its other side. """
		self.flip.setEasingCurve(QEasingCurve.Type.OutCubic)
		self.flip.valueChanged.connect(self.update)

	def lay_out(self) -> None:
		""" Places the rows of the submenu shown, or the first rows, in sections, and sizes the paper and the window to them.

		The paper also grows to hold the options of a row that has room for them neither under it nor above it.
		"""
		sections = [[Back(self.path[-1].label)], *self.path[-1].sections] if self.path else self.sections
		self.rows = []
		self.lines = []
		y = MARGIN + TOP
		for index, section in enumerate(sections):
			if index:
				self.lines.append(y + GAP / 2)
				y += GAP
			for row in section:
				self.rows.append((row, QRectF(MARGIN + 6, y, WIDTH - 12, ROW)))
				y += ROW
		bottom = y + 8
		for row, rect in self.rows:
			if isinstance(row, Choice | Checklist):
				height = min(len(row.options), MAX_OPTIONS) * OPTION
				if rect.top() - height < MARGIN + TOP:
					bottom = max(bottom, rect.bottom() + height + 6)
		self.box = QRectF(MARGIN, MARGIN, WIDTH, bottom - MARGIN)
		self.cross = QPointF(self.box.right() - 6, self.box.top() + 2)
		self.resize(round(WIDTH + 2 * MARGIN), round(self.box.bottom() + MARGIN))

	def enter(self, submenu: Submenu | None) -> None:
		""" Shows the rows of `submenu`, or for None goes back to the rows the one shown was opened from.
		The menu stays by its icon, growing or shrinking from the side away from it. """
		if submenu:
			if submenu.opening:
				submenu.opening()
			self.path.append(submenu)
		elif self.path:
			self.path.pop()
		self.stop_recording()
		self.opened = None
		self.hovered = None
		self.glide.stop()
		self.highlight = QRectF()
		self.lay_out()
		if self.isVisible():
			self.move(self.place(self.anchor, self.area))
		self.update()

	def toggle_by(self, anchor: QRect) -> None:
		""" Slides the menu out of `anchor`, the icon's place on the screen, above it or below it when the top is too close.

		The menu closes instead while it is up, as the click on the icon that opened it closes it again.
		"""
		if self.isVisible():
			self.close()
			return
		self.anchor = anchor
		self.area = (QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()).availableGeometry()
		self.move(self.place(anchor, self.area))
		self.show()
		self.raise_()
		self.activateWindow()
		self.mouse_was_down = mouse_down()
		self.watch.start()
		self.appear.setDirection(QAbstractAnimation.Direction.Forward)
		if self.appear.state() != QAbstractAnimation.State.Running:
			self.appear.start()

	def place(self, anchor: QRect, area: QRect) -> QPoint:
		""" Where the menu goes by `anchor`, its paper kept inside `area`, the free part of a screen. It sets `rise`. """
		left = min(max(anchor.center().x() - WIDTH / 2, area.left() + 4), area.right() - WIDTH - 4)
		top = anchor.top() - 8 - self.box.height()
		self.rise = 1.0 if top >= area.top() else -1.0
		if self.rise < 0:
			top = min(anchor.bottom() + 8, area.bottom() - self.box.height() - 4)
		return QPoint(round(left - MARGIN), round(top - MARGIN))

	@override
	def closeEvent(self, event: QCloseEvent) -> None:
		""" Fades the menu out instead of closing it at once. """
		event.ignore()
		self.appear.setDirection(QAbstractAnimation.Direction.Backward)
		if self.appear.state() != QAbstractAnimation.State.Running:
			self.appear.start()

	def hide_if_faded(self) -> None:
		if self.appear.direction() == QAbstractAnimation.Direction.Backward:
			self.hide()

	def watch_mouse(self) -> None:
		""" Closes the menu when a mouse button goes down away from it, on another app, on the desktop or on her. """
		down = mouse_down()
		if down and not self.mouse_was_down and not self.box.contains(self.mapFromGlobal(QCursor.pos().toPointF())):
			self.close()
		self.mouse_was_down = down

	def record_keys(self) -> None:
		""" Gathers the keys held, and once they are all released makes them the shortcut of the row being recorded. """
		if down := keys_down():
			self.recorded.update(down)
			return
		if not self.recording or not self.recorded:
			return
		keys = tuple(sorted(self.recorded))
		if len(keys) > KEYS_PER_SLOT:
			self.recorded = set()
			self.too_many = True
			self.update()
			return
		if keys != ESCAPE:
			self.recording.keys = () if keys in ERASERS else keys
			self.recording.changed(self.recording.keys)
		self.stop_recording()

	def stop_recording(self) -> None:
		self.recording = None
		self.too_many = False
		self.listen.stop()
		self.update()

	@override
	def keyPressEvent(self, event: QKeyEvent) -> None:
		if event.key() == Qt.Key.Key_Escape and not self.recording:
			if self.opened:
				self.opened = None
				self.update()
			elif self.path:
				self.enter(None)
			else:
				self.close()

	@override
	def changeEvent(self, event: QEvent) -> None:
		if event.type() == QEvent.Type.ActivationChange and self.isVisible() and not self.isActiveWindow():
			self.close()

	@override
	def hideEvent(self, event: QHideEvent) -> None:
		self.watch.stop()
		self.stop_recording()
		self.hover(None)
		self.sliding = None
		self.opened = None
		self.pressed = False
		if self.path:
			self.path.clear()
			self.lay_out()
		self.closed.emit()

	@override
	def mouseMoveEvent(self, event: QMouseEvent) -> None:
		if self.sliding:
			self.slide(*self.sliding, event.position().x())
			return
		if self.opened:
			# The list tints the option under the cursor, never the rows it covers
			self.hover(None)
			self.update()
			return
		self.hover(self.row_at(event.position()))

	@override
	def leaveEvent(self, event: QEvent) -> None:
		if not self.sliding:
			self.hover(None)

	@override
	def mousePressEvent(self, event: QMouseEvent) -> None:
		""" Drags a slider, or closes the menu on its cross or on its transparent margin. """
		point = event.position()
		if not self.box.contains(point) or (point - self.cross).manhattanLength() <= 1.4 * BUTTON_RADIUS:
			self.close()
			return
		self.pressed = True
		if self.opened:
			return

		index = self.row_at(event.position())
		if index is not None and isinstance(row := self.rows[index][0], Slider):
			self.sliding = (row, self.rows[index][1])
			self.slide(*self.sliding, event.position().x())

	@override
	def mouseReleaseEvent(self, event: QMouseEvent) -> None:
		pressed, self.pressed = self.pressed, False
		if self.sliding or not pressed:
			self.sliding = None
			return
		if self.opened:
			self.pick(*self.opened, event.position())
			return

		index = self.row_at(event.position())
		match self.rows[index][0] if index is not None else None:
			case Entry() as entry:
				entry.run()
				self.close()
			case Switch() as switch:
				switch.on = not switch.on
				switch.toggled(switch.on)
				self.flipped = switch
				self.flip.start()
			case Choice() | Checklist() as listed:
				self.open_list(listed)
			case Submenu() as submenu:
				self.enter(submenu)
			case Back():
				self.enter(None)
			case KeyPicker() as picker:
				self.recording = picker
				self.recorded = set()
				self.listen.start()
				self.update()
			case _:
				pass

	@override
	def wheelEvent(self, event: QWheelEvent) -> None:
		if self.opened:
			self.scroll_list(-round(event.angleDelta().y() / 120))
			return
		index = self.row_at(event.position())
		if index is not None and isinstance(row := self.rows[index][0], Slider):
			self.set_value(row, row.value + row.step * event.angleDelta().y() / 120)

	def open_list(self, listed: Listed) -> None:
		""" Lists the options of `listed` under its row, scrolled to show the one picked. """
		self.opened = (listed, next(rect for row, rect in self.rows if row is listed))
		picked = listed.index if isinstance(listed, Choice) else min(listed.chosen, default=0)
		self.first = 0
		self.scroll_list(picked - MAX_OPTIONS + 1)
		self.update()

	def scroll_list(self, by: int) -> None:
		""" Moves the open list `by` options, within its first and last. """
		if self.opened:
			self.first = max(0, min(self.first + by, len(self.opened[0].options) - MAX_OPTIONS))
			self.update()

	def pick(self, listed: Listed, row: QRectF, point: QPointF) -> None:
		""" Picks the option of the open `listed` under `point` and closes its list, which a click anywhere else only closes.
		The option of a checklist is checked or unchecked instead, its list staying open. """
		boxes = option_rects(row, len(listed.options), self.box, self.first)
		index = next((self.first + index for index, box in enumerate(boxes) if box.contains(point)), None)
		match listed:
			case Checklist() if index is not None:
				listed.chosen ^= {index}
				listed.changed(tuple(sorted(listed.chosen)))
				self.update()
				return
			case Choice() if index is not None and index != listed.index:
				listed.index = index
				listed.picked(index)
			case _:
				pass
		self.opened = None
		self.update()

	def row_at(self, point: QPointF) -> int | None:
		return next((index for index, (_, rect) in enumerate(self.rows) if rect.contains(point)), None)

	def hover(self, index: int | None) -> None:
		""" Glides the tint to the row at `index`, or takes it off for None. """
		if index == self.hovered:
			return
		self.hovered = index
		self.glide.stop()
		if index is None or self.highlight.isEmpty():
			self.highlight = QRectF() if index is None else self.rows[index][1]
			self.update()
			return
		self.glide.setStartValue(self.highlight)
		self.glide.setEndValue(self.rows[index][1])
		self.glide.start()

	def on_glide(self, rect: QRectF) -> None:
		self.highlight = rect
		self.update()

	def slide(self, slider: Slider, rect: QRectF, x: float) -> None:
		track = slider_track(rect)
		self.set_value(slider, (x - track.left()) / track.width())

	def set_value(self, slider: Slider, value: float) -> None:
		value = slider.snap(value)
		if value != slider.value:
			slider.value = value
			slider.changed(value)
			self.update()

	@override
	def paintEvent(self, event: QPaintEvent) -> None:
		painter = QPainter(self)
		painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.TextAntialiasing)
		shown = float(self.appear.currentValue())
		painter.setOpacity(shown)
		painter.translate(0, self.rise * SLIDE_PX * (1 - shown))
		shape = QPainterPath()
		shape.addRoundedRect(self.box, 16, 16)
		paint_shadow(painter, shape)
		paint_paper(painter, shape, self.box, now=0.0)
		paint_twinkles(painter, self.box, now=0.0)
		paint_tag(painter, self.box, now=0.0)
		paint_button(painter, self.cross, hide=False)

		painter.setPen(QPen(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 45), 1))
		for y in self.lines:
			painter.drawLine(QPointF(self.box.left() + 18, y), QPointF(self.box.right() - 18, y))
		if not self.highlight.isEmpty():
			paint_hover(painter, self.highlight)
		for index, (row, rect) in enumerate(self.rows):
			self.paint_row(painter, row, rect, hovered=index == self.hovered)
		if self.opened:
			paint_options(painter, *self.opened, self.box, self.first, self.mapFromGlobal(QCursor.pos().toPointF()))

	@stp.overridable
	def paint_row(self, painter: QPainter, row: Row, rect: QRectF, *, hovered: bool) -> None:
		painter.setPen(ACCENT if hovered else MUTED)
		painter.setFont(QFont(ICONS, 11))
		painter.drawText(QRectF(rect.left() + 6, rect.top(), 24, rect.height()), Qt.AlignmentFlag.AlignCenter, row.glyph)
		painter.setPen(INK)
		painter.setFont(QFont("Segoe UI", 10, QFont.Weight.DemiBold if isinstance(row, Back) else QFont.Weight.Normal))
		painter.drawText(rect.adjusted(38, 0, 0, 0), Qt.AlignmentFlag.AlignVCenter, row.label)
		match row:
			case Slider():
				paint_slider(painter, slider_track(rect), row.value)
				painter.setPen(MUTED)
				painter.setFont(QFont("Segoe UI", 9))
				right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
				painter.drawText(rect.adjusted(0, 0, -8, 0), right, row.shown)
			case Switch():
				flipping = row is self.flipped and self.flip.state() == QAbstractAnimation.State.Running
				knob = float(self.flip.currentValue()) if flipping else 1.0
				paint_switch(painter, QRectF(rect.right() - 46, rect.center().y() - 9, 36, 18), knob if row.on else 1 - knob)
			case KeyPicker():
				painter.setPen(ACCENT if row is self.recording else MUTED)
				painter.setFont(QFont("Segoe UI", 9))
				asked = f"At most {KEYS_PER_SLOT} keys..." if self.too_many else "Press the keys..."
				shown = asked if row is self.recording else shortcut_name(row.keys) or "None"
				painter.drawText(rect.adjusted(0, 0, -8, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, shown)
			case Choice():
				paint_value(painter, row.options[row.index], rect, CHEVRON_DOWN, hovered=hovered)
			case Checklist():
				paint_value(painter, row.shown, rect, CHEVRON_DOWN, hovered=hovered)
			case Submenu():
				paint_value(painter, "", rect, CHEVRON_RIGHT, hovered=hovered)
			case Entry() | Back():
				pass


# Functions
def mouse_down() -> bool:
	""" Whether a mouse button is down, wherever the cursor is, which Qt only tells of its own windows. """
	return any(ctypes.windll.user32.GetAsyncKeyState(button) & 0x8000 for button in MOUSE_BUTTONS)


def paint_value(painter: QPainter, value: str, row: QRectF, chevron: str, *, hovered: bool) -> None:
	""" `value` at the right end of a row, cut to `SHOWN_WIDTH`, before a `chevron` that tells a click shows more. """
	painter.setPen(ACCENT if hovered else MUTED)
	painter.setFont(QFont("Segoe UI", 9))
	right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
	value = painter.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, round(SHOWN_WIDTH))
	painter.drawText(row.adjusted(0, 0, -26, 0), right, value)
	painter.setFont(QFont(ICONS, 8))
	painter.drawText(row.adjusted(0, 0, -8, 0), right, chevron)


def option_rects(row: QRectF, count: int, page: QRectF | None = None, first: int = 0) -> list[QRectF]:
	""" Where the options of a `Choice` or a `Checklist` are listed when it opens, at most `MAX_OPTIONS` from the one at `first`:
	under the right end of its row, or above it when the bottom of the `page` they are drawn on leaves no room under it.

	>>> [box.top() for box in option_rects(QRectF(0, 100, 200, 34), 3)]
	[134.0, 160.0, 186.0]
	>>> [box.top() for box in option_rects(QRectF(0, 150, 200, 34), 9, QRectF(0, 0, 200, 220), first=5)]
	[46.0, 72.0, 98.0, 124.0]
	"""
	shown = min(count - first, MAX_OPTIONS)
	top = row.bottom()
	if page is not None and top + shown * OPTION > page.bottom() and row.top() - shown * OPTION >= page.top():
		top = row.top() - shown * OPTION
	width = min(row.width() - 38, max(OPTIONS_WIDTH, row.width() * 0.75))
	return [QRectF(row.right() - width, top + index * OPTION, width, OPTION) for index in range(shown)]


def paint_options(painter: QPainter, listed: Listed, row: QRectF, page: QRectF, first: int, pointer: QPointF) -> None:
	""" The options of an open `listed` from `first`, over the rows around it.
	Those picked are in the accent, a checked one with a check mark, and the one under `pointer` is tinted. """
	boxes = option_rects(row, len(listed.options), page, first)
	whole = boxes[0].united(boxes[-1])
	painter.setPen(QPen(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 90), 1))
	painter.setBrush(QColor(255, 253, 249))
	painter.drawRoundedRect(whole, 8, 8)
	if pointed := next((box for box in boxes if box.contains(pointer)), None):
		paint_hover(painter, pointed.adjusted(3, 2, -3, -2))

	picked = {listed.index} if isinstance(listed, Choice) else listed.chosen
	for index, box in enumerate(boxes, start=first):
		painter.setPen(ACCENT if index in picked else INK)
		painter.setFont(QFont("Segoe UI", 9))
		text = painter.fontMetrics().elidedText(listed.options[index], Qt.TextElideMode.ElideRight, round(box.width() - 34))
		painter.drawText(box.adjusted(10, 0, -24, 0), Qt.AlignmentFlag.AlignVCenter, text)
		if isinstance(listed, Checklist) and index in picked:
			painter.setFont(QFont(ICONS, 8))
			painter.drawText(box.adjusted(0, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, CHECKED)

	if len(listed.options) > len(boxes):
		paint_scroll_bar(painter, whole, first / len(listed.options), len(boxes) / len(listed.options))


def paint_scroll_bar(painter: QPainter, list_box: QRectF, start: float, share: float) -> None:
	""" A thin bar at the right of a list longer than it shows, from `start` down a `share` of its height. """
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 110))
	height = list_box.height()
	painter.drawRoundedRect(QRectF(list_box.right() - 4, list_box.top() + start * height, 2, share * height), 1, 1)


def paint_hover(painter: QPainter, rect: QRectF) -> None:
	tint = QLinearGradient(rect.topLeft(), rect.topRight())
	tint.setColorAt(0, QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 46))
	tint.setColorAt(1, QColor(GOLD.red(), GOLD.green(), GOLD.blue(), 30))
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(tint)
	painter.drawRoundedRect(rect, 10, 10)


def slider_track(row: QRectF) -> QRectF:
	return QRectF(row.left() + TRACK_LEFT, row.center().y() - 2, row.width() - TRACK_LEFT - 46, 4)


def paint_slider(painter: QPainter, track: QRectF, value: float) -> None:
	""" A rounded track filled from its left up to `value`, from 0 to 1, with a knob there. """
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(INK.red(), INK.green(), INK.blue(), 34))
	painter.drawRoundedRect(track, 2, 2)
	filled = QLinearGradient(track.topLeft(), track.topRight())
	filled.setColorAt(0, ACCENT)
	filled.setColorAt(1, GOLD)
	painter.setBrush(filled)
	painter.drawRoundedRect(QRectF(track.left(), track.top(), track.width() * value, track.height()), 2, 2)
	knob = QPointF(track.left() + track.width() * value, track.center().y())
	painter.setPen(QPen(ACCENT, 1.6))
	painter.setBrush(QColor(255, 253, 249))
	painter.drawEllipse(knob, 7, 7)


def paint_switch(painter: QPainter, track: QRectF, on: float) -> None:
	""" A pill whose knob sits on its right and fills it with the accent at `on` 1, on its left at 0. """
	radius = track.height() / 2
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(INK.red(), INK.green(), INK.blue(), 46))
	painter.drawRoundedRect(track, radius, radius)
	painter.save()
	painter.setOpacity(painter.opacity() * on)
	painter.setBrush(ACCENT)
	painter.drawRoundedRect(track, radius, radius)
	painter.restore()
	knob = QPointF(track.left() + radius + (track.width() - 2 * radius) * on, track.center().y())
	painter.setBrush(QColor(255, 253, 249))
	painter.drawEllipse(knob, radius - 3, radius - 3)

