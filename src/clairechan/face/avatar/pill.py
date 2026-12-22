""" The pill she shrinks to while a long task runs. """
# Imports
import time
from typing import override

import stouputils as stp
from PySide6.QtCore import QPoint, QRectF, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import (
	QBrush,
	QColor,
	QConicalGradient,
	QGuiApplication,
	QHideEvent,
	QLinearGradient,
	QMouseEvent,
	QPainter,
	QPainterPath,
	QPaintEvent,
	QPen,
)
from PySide6.QtWidgets import QWidget

from clairechan.config import frame_interval_ms
from clairechan.face.avatar import CLICK_SLOP, LONG_PRESS_MS, face
from clairechan.face.effects import ACCENT

# Constants
PILL_SIZE: int = 64
PILL_SPIN_DEG_S: float = 270.0
""" Degrees per second of the pill's arc, whatever the refresh rate of its screen. """


# Classes
@stp.inheritable
class Pill(QWidget):
	""" Her face in a disc ringed by a spinning arc, shown in her place while a long task runs. """
	fps: str = "VSync"
	""" Frame rate its arc spins at, one of `FPS_CHOICES`. """
	clicked = Signal()
	menu_requested = Signal()
	""" A right click, which opens the menu of her tray icon by the pill. """

	def __init__(self, zoom: float = 1.0) -> None:
		""" The pill, laid out at its default size and drawn `zoom` times larger. """
		super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
		self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
		self.dreaming = False
		""" Whether the dream runs, which she wears on her pill: her eyes closed under a crescent moon. """
		self.set_zoom(zoom)
		self.settings = QSettings("ClaireChan", "overlay")
		self.press_origin = QPoint()
		self.press_offset = QPoint()
		self.dragging = False
		self.long_press = QTimer(self)
		self.long_press.setSingleShot(True)
		self.long_press.setInterval(LONG_PRESS_MS)
		self.long_press.timeout.connect(self.start_drag)
		self.angle = 0
		self.waiting = 0
		""" How many permission requests stay open, shown as a badge. """
		self.spin = QTimer(self)
		self.spin.setInterval(30)
		self.spin.timeout.connect(self.turn)

	def set_fps(self, fps: str) -> None:
		self.fps = fps
		if self.spin.isActive():
			self.spin.setInterval(frame_interval_ms(fps, self.screen().refreshRate()))

	def set_zoom(self, zoom: float) -> None:
		self.zoom = zoom
		self.resize(round(PILL_SIZE * zoom), round(PILL_SIZE * zoom))
		self.face = face(round(PILL_SIZE * zoom), pose="idle_blink" if self.dreaming else "idle")

	def show_at(self, corner: QPoint) -> None:
		""" Shows the pill with its bottom-right corner where it was dropped while that screen is plugged in, else on `corner`. """
		saved = self.settings.value("pill_pos")
		if isinstance(saved, QPoint) and QGuiApplication.screenAt(saved - QPoint(1, 1)):
			corner = saved
		self.move(corner - QPoint(self.width(), self.height()))
		self.show()
		self.spin.setTimerType(Qt.TimerType.PreciseTimer)
		self.spin.setInterval(frame_interval_ms(self.fps, self.screen().refreshRate()))
		self.spin.start()

	def set_waiting(self, count: int) -> None:
		self.waiting = count
		self.update()

	def set_dreaming(self, *, dreaming: bool) -> None:
		self.dreaming = dreaming
		self.set_zoom(self.zoom)
		self.update()

	def turn(self) -> None:
		self.angle = -PILL_SPIN_DEG_S * time.monotonic() % 360
		self.update()

	@override
	def hideEvent(self, event: QHideEvent) -> None:
		self.spin.stop()
		self.stop_drag()

	@override
	def paintEvent(self, event: QPaintEvent) -> None:
		painter = QPainter(self)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing)
		painter.scale(self.zoom, self.zoom)
		ring = QRectF(4, 4, PILL_SIZE - 8, PILL_SIZE - 8)
		disc = QPainterPath()
		disc.addEllipse(ring)
		painter.setClipPath(disc)
		painter.drawPixmap(ring.toRect(), self.face)
		painter.setClipping(False)
		rim = QLinearGradient(ring.topLeft(), ring.bottomRight())
		rim.setColorAt(0, QColor(120, 140, 235) if self.dreaming else QColor(255, 220, 180))
		rim.setColorAt(1, QColor(22, 30, 86) if self.dreaming else QColor(158, 62, 28))
		painter.setPen(QPen(QBrush(rim), 4))
		painter.drawEllipse(ring)
		# A comet: bright at the head of the arc, fading out along its tail
		sweep = QConicalGradient(ring.center(), self.angle)
		sweep.setColorAt(0, QColor(255, 226, 190))
		sweep.setColorAt(0.12, ACCENT)
		sweep.setColorAt(0.31, QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 0))
		painter.setPen(QPen(QBrush(sweep), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
		painter.drawArc(ring, round(self.angle * 16), 110 * 16)
		if self.dreaming:
			paint_crescent(painter)
		if self.waiting:
			badge = QRectF(PILL_SIZE - 26, 0, 26, 26)
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(ACCENT)
			painter.drawEllipse(badge)
			font = painter.font()
			font.setPixelSize(16)
			font.setBold(True)
			painter.setFont(font)
			painter.setPen(Qt.GlobalColor.white)
			painter.drawText(badge, Qt.AlignmentFlag.AlignCenter, str(self.waiting))

	@override
	def mousePressEvent(self, event: QMouseEvent) -> None:
		if event.button() == Qt.MouseButton.RightButton:
			self.menu_requested.emit()
			return
		self.press_origin = event.globalPosition().toPoint()
		self.press_offset = self.press_origin - self.pos()
		self.long_press.start()

	@override
	def mouseMoveEvent(self, event: QMouseEvent) -> None:
		cursor = event.globalPosition().toPoint()
		if self.dragging:
			self.move(cursor - self.press_offset)
		elif self.long_press.isActive() and (cursor - self.press_origin).manhattanLength() > CLICK_SLOP:
			self.long_press.stop()

	@override
	def mouseReleaseEvent(self, event: QMouseEvent) -> None:
		if self.long_press.isActive():
			self.long_press.stop()
			self.clicked.emit()
		elif self.dragging:
			self.stop_drag()
			self.settings.setValue("pill_pos", self.pos() + QPoint(self.width(), self.height()))

	def start_drag(self) -> None:
		self.dragging = True
		self.setCursor(Qt.CursorShape.ClosedHandCursor)

	def stop_drag(self) -> None:
		self.long_press.stop()
		self.dragging = False
		self.unsetCursor()


# Functions
def paint_crescent(painter: QPainter) -> None:
	""" A crescent moon on a night disc, at the top left of the pill. """
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(22, 30, 86))
	painter.drawEllipse(QRectF(0, 0, 26, 26))
	moon = QPainterPath()
	moon.addEllipse(QRectF(5, 5, 16, 16))
	shade = QPainterPath()
	shade.addEllipse(QRectF(10, 2, 15, 15))
	painter.setBrush(QColor(247, 231, 166))
	painter.drawPath(moon.subtracted(shade))

