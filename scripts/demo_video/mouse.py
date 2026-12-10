""" The mouse of the demo video: where its pointer goes and when its button is down, and her tray menu it drives. """
# Imports
from dataclasses import dataclass

from cards import pointer
from PySide6.QtCore import QAbstractAnimation, QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QMouseEvent, QPainter, QRegion, QTransform
from PySide6.QtWidgets import QWidget
from scenery import HEIGHT, TASKBAR, TRAY_ICON, WIDTH

from clairechan.face.menu import HOVER_MS, SHOW_MS, Menu
from clairechan.face.menu.rows import Choice, Submenu

# Constants
SCREEN: QRect = QRect(0, 0, WIDTH, round(HEIGHT - TASKBAR))
""" The part of the desktop the menu stays inside. """


# Classes
@dataclass(frozen=True)
class Move:
	""" The pointer going to `to` in `seconds`, its button down all the way when `held`. """
	to: QPointF
	seconds: float
	held: bool


@dataclass(frozen=True)
class Gesture:
	""" Moves made one after the other from `origin`, starting at the second `start` of the video. """
	start: float
	origin: QPointF
	moves: tuple[Move, ...]

	def at(self, now: float) -> tuple[QPointF, bool]:
		""" Where the pointer is at `now`, easing in and out of each move, and whether its button is down. """
		start, origin = self.start, self.origin
		for move in self.moves:
			if now < start + move.seconds:
				progress = (now - start) / move.seconds
				return origin + (move.to - origin) * (progress * progress * (3 - 2 * progress)), move.held
			start, origin = start + move.seconds, move.to
		return origin, False

	def end(self) -> float:
		return self.start + sum(move.seconds for move in self.moves)


# Follows its gesture on each frame, and opens and closes the menu as it clicks
class Hand:
	""" The pointer and her tray menu, which no event loop animates: `follow` plays both on the video's clock. """

	def __init__(self, menu: Menu) -> None:
		self.menu = menu
		self.gesture = Gesture(-10.0, QPointF(1250, 560), ())
		self.point, self.held = self.gesture.origin, False
		self.since = 0.0
		""" When the pointer last came into sight. """
		self.opened: float | None = None
		""" When the menu last started opening or closing, None while it is closed. """
		self.direction = QAbstractAnimation.Direction.Forward
		self.glided = 0.0

	def list_engines(self, now: float) -> None:
		""" Clicks her tray icon, its Appearance then its Voice submenu, lists the voice engines, and clicks away. """
		self.menu.area = SCREEN
		self.menu.move(self.menu.place(TRAY_ICON.toRect(), SCREEN))
		corner = self.menu.pos().toPointF()
		rows = {row.label: (row, rect.center() + corner) for row, rect in self.menu.rows if isinstance(row, Submenu)}
		self.menu.unfold(rows["Voice"][0])
		flyout = self.menu.chain()[-1]
		engine = next(rect.center() for row, rect in flyout.rows if isinstance(row, Choice) and row.label == "Engine")
		engine += flyout.pos().toPointF()
		away = QPointF(flyout.pos().x() - 380, corner.y() + self.menu.box.top() + 40)
		self.menu.unfold(None)
		icon = TRAY_ICON.center()
		self.point_at(
			now, *click(icon, 0.45), *click(rows["Appearance"][1], 0.4, rest=0.9), *click(rows["Voice"][1], 0.35, rest=0.5),
			*click(engine, 0.4, rest=1.5), *click(away, 0.4),
		)

	def point_at(self, now: float, *moves: Move) -> None:
		if now > self.gesture.end() + 1.0:
			self.since = now
		self.gesture = Gesture(now, self.point, moves)

	def follow(self, now: float) -> None:
		""" Moves the pointer along its gesture, the menu following it as it does the mouse, and plays the menu's animations. """
		point, held = self.gesture.at(now)
		if self.opened is not None:
			self.send(QEvent.Type.MouseMove, point, now)
		if held and not self.held and self.opened is not None:
			self.send(QEvent.Type.MouseButtonPress, point, now)
		elif self.held and not held:
			self.release(point, now)
		self.point, self.held = point, held

		if self.opened is not None:
			self.animate(now)

	def release(self, point: QPointF, now: float) -> None:
		""" Opens the menu on a click on her tray icon, as `Tray.on_activated` does, or hands it the click. """
		if self.opened is not None:
			self.send(QEvent.Type.MouseButtonRelease, point, now)
		elif TRAY_ICON.contains(point):
			self.menu.unfold(None)
			self.menu.area = SCREEN
			self.menu.move(self.menu.place(TRAY_ICON.toRect(), SCREEN))
			self.menu.appear.setDirection(QAbstractAnimation.Direction.Forward)
			self.opened, self.direction = now, QAbstractAnimation.Direction.Forward

	def send(self, kind: QEvent.Type, point: QPointF, now: float) -> None:
		""" Hands the menu, or the submenu under `point`, the mouse event it gets with the pointer there on the desktop. """
		menu = next((m for m in reversed(self.menu.chain()) if m.sliding or m.box.contains(point - m.pos().toPointF())), self.menu)
		button = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseMove else Qt.MouseButton.LeftButton
		event = QMouseEvent(kind, point - menu.pos().toPointF(), point, button, button, Qt.KeyboardModifier.NoModifier)
		hovered = menu.hovered
		match kind:
			case QEvent.Type.MouseButtonPress:
				menu.mousePressEvent(event)
			case QEvent.Type.MouseButtonRelease:
				menu.mouseReleaseEvent(event)
			case _:
				menu.mouseMoveEvent(event)
		if menu.hovered != hovered:
			self.glided = now

	def animate(self, now: float) -> None:
		""" Sets the menu's animations to where they are at `now`, and forgets the menu once it has closed. """
		if self.menu.appear.direction() != self.direction:
			self.opened, self.direction = now, self.menu.appear.direction()
		elapsed = round(1000 * (now - (self.opened or now)))
		closing = self.direction == QAbstractAnimation.Direction.Backward
		self.menu.appear.setCurrentTime(max(0, SHOW_MS - elapsed) if closing else min(SHOW_MS, elapsed))
		for submenu in self.menu.chain()[1:]:
			submenu.appear.setCurrentTime(SHOW_MS)

		if self.menu.glide.state() == QAbstractAnimation.State.Running:
			self.menu.glide.setCurrentTime(min(HOVER_MS, round(1000 * (now - self.glided))))
		if closing and elapsed >= SHOW_MS:
			self.opened = None

	def draw(self, painter: QPainter, camera: QTransform, now: float) -> None:
		""" The menu while it is open, then the pointer while it moves, with a ring while its button is down. """
		if self.opened is not None:
			for menu in self.menu.chain():
				painter.setTransform(QTransform().translate(menu.x(), menu.y()) * camera)
				menu.render(painter, QPoint(), QRegion(), QWidget.RenderFlag.DrawChildren)
		shown = min(1.0, (now - self.since) / 0.2, (self.gesture.end() + 1.0 - now) / 0.3)
		if shown > 0:
			painter.setTransform(camera)
			painter.setOpacity(shown)
			pointer(painter, self.point, 1.0 if self.held else None)
			painter.setOpacity(1)
		painter.resetTransform()


# Functions
def click(at: QPointF, seconds: float, rest: float = 0.15) -> tuple[Move, ...]:
	""" The pointer going to `at` in `seconds`, then clicking there and resting `rest` seconds. """
	return Move(at, seconds, held=False), Move(at, 0.1, held=True), Move(at, rest, held=False)

