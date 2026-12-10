""" The menu of her tray icon, on the warm paper of her bubble, which slides out by the icon and fades away once a row is picked.
Its submenus slide out beside it, and a row says what it does as the cursor stays on it. """
# Imports
import ctypes
import weakref
from collections.abc import Mapping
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
	QHelpEvent,
	QHideEvent,
	QKeyEvent,
	QMouseEvent,
	QPainter,
	QPainterPath,
	QPaintEvent,
	QPen,
	QRegion,
	QWheelEvent,
)
from PySide6.QtWidgets import QApplication, QToolTip, QWidget

from clairechan.face.bubble.paper import BUTTON_RADIUS, paint_button, paint_paper, paint_shadow, paint_tag, paint_twinkles
from clairechan.face.effects import ACCENT
from clairechan.face.markdown import INK
from clairechan.face.menu.painting import (
	ICONS,
	MAX_OPTIONS,
	MUTED,
	OPTION,
	option_rects,
	paint_hover,
	paint_options,
	paint_slider,
	paint_switch,
	paint_value,
	slider_track,
)
from clairechan.face.menu.rows import Checklist, Choice, Entry, KeyPicker, Listed, Row, Slider, Submenu, Switch
from clairechan.voice.push_to_talk import KEYS_PER_SLOT, POLL_S, keys_down, shortcut_name

# Constants
WIDTH: float = 270.0
MARGIN: float = 22.0
""" Room around the paper for its shadow, its name tag and its slide. """
TOP: float = 18.0
""" Room under the name tag straddling the top edge. """
FLYOUT_TOP: float = 8.0
""" Room above the first row of a submenu, which has no name tag. """
BESIDE: float = 4.0
""" Gap between the paper of a menu and the one of its submenu. """
SUBMENU_MS: int = 150
""" How long the cursor rests on a row before its submenu opens, or before another row closes the one open. """
ROW: float = 34.0
GAP: float = 11.0
""" Height between two sections, a thin line running across it. """
SHOW_MS: int = 170
SLIDE_PX: float = 10.0
""" How far the menu slides in from the icon it opens by. """
HOVER_MS: int = 120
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


# Classes
@stp.inheritable
class Menu(QWidget):
	""" A window of rows in sections, above her own, which closes on its cross, on Escape, and on a click anywhere else.

	It is no Qt popup: Qt closes a popup when the app loses the focus, which an app opened from its tray icon never had.
	A submenu is a menu of its own with an `owner`, which never takes the focus: the first menu handles the keys.
	"""
	closed = Signal()
	""" The menu faded out. """

	def __init__(self, sections: list[list[Row]], owner: Menu | None = None, hints: Mapping[str, str] | None = None) -> None:
		flags = Qt.WindowType.Tool | Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint
		flags |= Qt.WindowType.NoDropShadowWindowHint
		super().__init__(owner, flags | Qt.WindowType.WindowDoesNotAcceptFocus if owner else flags)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
		self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, on=owner is not None)
		self.setAttribute(Qt.WidgetAttribute.WA_AlwaysShowToolTips)
		self.setStyleSheet(
			f"QToolTip {{ background: #fffdf9; color: {INK.name()}; border: 1px solid {ACCENT.name()}; padding: 4px 6px; }}"
		)
		self.setMouseTracking(True)
		self.sections = sections
		self.owner: Menu | None = weakref.proxy(owner) if owner else None
		self.hints = hints or {}
		""" What a row says as the cursor stays on it, by its label. """
		self.unfolded: Submenu | None = None
		self.flyout: Menu | None = None
		""" The menu of the `unfolded` submenu, beside this one. """
		self.rest = QTimer(self, interval=SUBMENU_MS, singleShot=True)
		self.rest.timeout.connect(self.unfold_hovered)
		self.rows: list[tuple[Row, QRectF]] = []
		self.lines: list[float] = []
		""" Heights of the lines between sections. """
		self.box = QRectF()
		self.cross = QPointF()
		""" The center of its close button, straddling the top edge as her bubble's does. """
		self.area = QRect()
		""" The free part of the screen the menu is on. """
		self.lay_out()
		self.offset = QPointF(0, SLIDE_PX)
		""" Where the menu slides in from: toward the icon it opens by, or toward the menu a submenu opens beside. """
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
		""" Places the rows in sections, and sizes the paper to them.

		The window leaves room above and below the paper for the longest list of its rows, which opens over its edge.
		"""
		listed = [row for section in self.sections for row in section if isinstance(row, Choice | Checklist)]
		room = max((min(len(row.options), MAX_OPTIONS) * OPTION for row in listed), default=0.0)
		top = MARGIN + room
		self.rows, self.lines = [], []
		y = top + (FLYOUT_TOP if self.owner else TOP)
		for index, section in enumerate(self.sections):
			if index:
				self.lines.append(y + GAP / 2)
				y += GAP
			for row in section:
				self.rows.append((row, QRectF(MARGIN + 6, y, WIDTH - 12, ROW)))
				y += ROW
		self.box = QRectF(MARGIN, top, WIDTH, y + 8 - top)
		self.cross = QPointF(self.box.right() - 6, self.box.top() + 2)
		self.resize(round(WIDTH + 2 * MARGIN), round(self.box.bottom() + room + MARGIN))

	def list_page(self) -> QRectF:
		""" Where the list of a row may open: the window, within the free part of the screen. """
		return QRectF(self.rect()).intersected(QRectF(self.area.translated(-self.pos())))

	def clip(self) -> None:
		""" Lets the clicks through the window, but on the paper, its margin and the open list, and never over the owner's paper. """
		shown = QRegion(self.box.adjusted(-MARGIN, -MARGIN, MARGIN, MARGIN).toRect())
		if self.opened:
			boxes = option_rects(self.opened[1], len(self.opened[0].options), self.list_page(), self.first)
			shown += QRegion(boxes[0].united(boxes[-1]).adjusted(-2, -2, 2, 2).toRect())
		if self.owner:
			shown -= QRegion(self.owner.box.translated((self.owner.pos() - self.pos()).toPointF()).toRect())
		self.setMask(shown)

	def unfold(self, submenu: Submenu | None) -> None:
		""" Shows `submenu` beside its row, in place of the one open, or only closes that one for None. """
		self.rest.stop()
		if submenu is self.unfolded:
			return
		if self.flyout:
			self.flyout.close()
		self.unfolded, self.flyout = submenu, None
		if submenu:
			if submenu.opening:
				submenu.opening()
			self.flyout = type(self)(submenu.sections, self, self.hints)
			row = next(rect for row, rect in self.rows if row is submenu)
			self.flyout.show_beside(self.box.translated(self.pos().toPointF()), self.pos().y() + row.top(), self.area)

	def show_beside(self, paper: QRectF, y: float, area: QRect) -> None:
		""" Slides a submenu out of its owner's `paper`, on its left, or on its right without room there,
		its first row level with `y` as far as `area` allows. All in screen pixels. """
		self.area = area
		to_left = paper.left() - BESIDE - WIDTH >= area.left() + 4
		left = paper.left() - BESIDE - WIDTH if to_left else paper.right() + BESIDE
		top = max(area.top() + 4, min(y - FLYOUT_TOP, area.bottom() - self.box.height() - 4))
		self.offset = QPointF(SLIDE_PX if to_left else -SLIDE_PX, 0)
		self.move(round(left - MARGIN), round(top - self.box.top()))
		self.clip()
		# A menu drawn off screen, as the demo video's, keeps its submenus off screen
		off_screen = Qt.WidgetAttribute.WA_DontShowOnScreen
		self.setAttribute(off_screen, on=self.first_menu().testAttribute(off_screen))
		self.show()
		self.raise_()
		self.appear.start()

	def chain(self) -> list[Menu]:
		""" This menu and the submenus open from it, the furthest last. """
		return [self, *(self.flyout.chain() if self.flyout else [])]

	def first_menu(self) -> Menu:
		return self.owner.first_menu() if self.owner else self

	def toggle_by(self, anchor: QRect) -> None:
		""" Slides the menu out of `anchor`, the icon's place on the screen, above it or below it when the top is too close.

		The menu closes instead while it is up, as the click on the icon that opened it closes it again.
		"""
		if self.isVisible():
			self.close()
			return
		self.area = (QGuiApplication.screenAt(anchor.center()) or QGuiApplication.primaryScreen()).availableGeometry()
		self.move(self.place(anchor, self.area))
		self.clip()
		self.show()
		self.raise_()
		self.activateWindow()
		self.mouse_was_down = mouse_down()
		self.watch.start()
		self.appear.setDirection(QAbstractAnimation.Direction.Forward)
		if self.appear.state() != QAbstractAnimation.State.Running:
			self.appear.start()

	def place(self, anchor: QRect, area: QRect) -> QPoint:
		""" Where the menu goes by `anchor`, its paper kept inside `area`, the free part of a screen. It sets `offset`. """
		left = min(max(anchor.center().x() - WIDTH / 2, area.left() + 4), area.right() - WIDTH - 4)
		top = anchor.top() - 8 - self.box.height()
		above = top >= area.top()
		self.offset = QPointF(0, SLIDE_PX if above else -SLIDE_PX)
		if not above:
			top = min(anchor.bottom() + 8, area.bottom() - self.box.height() - 4)
		return QPoint(round(left - MARGIN), round(top - self.box.top()))

	@override
	def closeEvent(self, event: QCloseEvent) -> None:
		""" Fades the menu out instead of closing it at once. """
		event.ignore()
		self.unfold(None)
		self.appear.setDirection(QAbstractAnimation.Direction.Backward)
		if self.appear.state() != QAbstractAnimation.State.Running:
			self.appear.start()

	def hide_if_faded(self) -> None:
		if self.appear.direction() == QAbstractAnimation.Direction.Backward:
			self.hide()

	def watch_mouse(self) -> None:
		""" Closes the menu when a mouse button goes down away from it, on another app, on the desktop or on her. """
		down = mouse_down()
		cursor = QCursor.pos()
		if down and not self.mouse_was_down and not any(menu.mask().contains(menu.mapFromGlobal(cursor)) for menu in self.chain()):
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
		menu = self.chain()[-1]
		if event.key() == Qt.Key.Key_Escape and not menu.recording:
			if menu.opened:
				menu.opened = None
				menu.clip()
				menu.update()
			elif menu.owner:
				menu.owner.unfold(None)
			else:
				self.close()

	@override
	def changeEvent(self, event: QEvent) -> None:
		lost = event.type() == QEvent.Type.ActivationChange and self.isVisible() and not self.owner and not self.isActiveWindow()
		if lost and QApplication.activeWindow() not in self.chain():
			self.close()

	@override
	def event(self, event: QEvent) -> bool:
		""" Shows the hint of the row the cursor stays on. """
		if not isinstance(event, QHelpEvent) or event.type() != QEvent.Type.ToolTip:
			return super().event(event)
		index = self.row_at(event.pos().toPointF())
		if index is not None and not self.opened and (hint := self.hints.get(self.rows[index][0].label)):
			QToolTip.showText(event.globalPos(), f"<qt>{hint}</qt>", self, self.rows[index][1].toRect())
		else:
			QToolTip.hideText()
		return True

	@override
	def hideEvent(self, event: QHideEvent) -> None:
		self.watch.stop()
		self.stop_recording()
		self.hover(None)
		self.sliding = None
		self.opened = None
		self.pressed = False
		self.unfold(None)
		QToolTip.hideText()
		self.closed.emit()
		if self.owner:
			self.deleteLater()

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
		""" Keeps the tint on the row of the open submenu, which the cursor may be on its way to. """
		if not self.sliding:
			self.hover(next((index for index, (row, _) in enumerate(self.rows) if row is self.unfolded), None))

	@override
	def mousePressEvent(self, event: QMouseEvent) -> None:
		""" Drags a slider, or closes the menu on its cross or on its transparent margin. """
		point = event.position()
		on_cross = not self.owner and (point - self.cross).manhattanLength() <= 1.4 * BUTTON_RADIUS
		if on_cross or not (self.box.contains(point) or self.opened):
			self.first_menu().close()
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
				self.first_menu().close()
			case Switch() as switch:
				switch.on = not switch.on
				switch.toggled(switch.on)
				self.flipped = switch
				self.flip.start()
			case Choice() | Checklist() as listed:
				self.open_list(listed)
			case Submenu() as submenu:
				self.unfold(submenu)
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
		self.clip()
		self.update()

	def scroll_list(self, by: int) -> None:
		""" Moves the open list `by` options, within its first and last. """
		if self.opened:
			self.first = max(0, min(self.first + by, len(self.opened[0].options) - MAX_OPTIONS))
			self.update()

	def pick(self, listed: Listed, row: QRectF, point: QPointF) -> None:
		""" Picks the option of the open `listed` under `point` and closes its list, which a click anywhere else only closes.
		The option of a checklist is checked or unchecked instead, its list staying open. """
		boxes = option_rects(row, len(listed.options), self.list_page(), self.first)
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
		self.clip()
		self.update()

	def row_at(self, point: QPointF) -> int | None:
		return next((index for index, (_, rect) in enumerate(self.rows) if rect.contains(point)), None)

	def hover(self, index: int | None) -> None:
		""" Glides the tint to the row at `index`, or takes it off for None. Its submenu follows once the cursor rests there. """
		if index == self.hovered:
			return
		self.hovered = index
		self.rest.stop()
		if index is not None:
			self.rest.start()
		self.glide.stop()
		if index is None or self.highlight.isEmpty():
			self.highlight = QRectF() if index is None else self.rows[index][1]
			self.update()
			return
		self.glide.setStartValue(self.highlight)
		self.glide.setEndValue(self.rows[index][1])
		self.glide.start()

	def unfold_hovered(self) -> None:
		""" Opens the submenu of the row hovered, or closes the one open, unless it is recording a shortcut. """
		if self.hovered is not None and not self.chain()[-1].recording:
			row = self.rows[self.hovered][0]
			self.unfold(row if isinstance(row, Submenu) else None)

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
		painter.translate(self.offset * (1 - shown))
		shape = QPainterPath()
		shape.addRoundedRect(self.box, 16, 16)
		paint_shadow(painter, shape)
		paint_paper(painter, shape, self.box, now=0.0)
		paint_twinkles(painter, self.box, now=0.0)
		if not self.owner:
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
			paint_options(painter, *self.opened, self.list_page(), self.first, self.mapFromGlobal(QCursor.pos().toPointF()))

	@stp.overridable
	def paint_row(self, painter: QPainter, row: Row, rect: QRectF, *, hovered: bool) -> None:
		painter.setPen(ACCENT if hovered else MUTED)
		painter.setFont(QFont(ICONS, 11))
		painter.drawText(QRectF(rect.left() + 6, rect.top(), 24, rect.height()), Qt.AlignmentFlag.AlignCenter, row.glyph)
		painter.setPen(INK)
		painter.setFont(QFont("Segoe UI", 10))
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
			case Entry():
				pass


# Functions
def mouse_down() -> bool:
	""" Whether a mouse button is down, wherever the cursor is, which Qt only tells of its own windows. """
	return any(ctypes.windll.user32.GetAsyncKeyState(button) & 0x8000 for button in MOUSE_BUTTONS)

