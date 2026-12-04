""" Claire on screen: the sprite overlay with her speech bubble, the pill she shrinks to during long tasks, and her chimes.

A click on her or on the pill opens the Remote Control session, or lists the conversations without Remote Control.
A long press on either lets you drag her somewhere else, and a right click on the pill opens the menu of her tray icon.
"""
# Imports
import math
import random
import time
from typing import override

import numpy as np
import sounddevice as sd
import stouputils as stp
from PySide6.QtCore import (
	QEasingCurve,
	QElapsedTimer,
	QParallelAnimationGroup,
	QPoint,
	QPointF,
	QPropertyAnimation,
	QRect,
	QRectF,
	QSettings,
	QSizeF,
	Qt,
	QTimer,
	QUrl,
	Signal,
)
from PySide6.QtGui import (
	QBrush,
	QColor,
	QConicalGradient,
	QDesktopServices,
	QGuiApplication,
	QHideEvent,
	QLinearGradient,
	QMouseEvent,
	QPainter,
	QPainterPath,
	QPaintEvent,
	QPen,
	QPixmap,
	QShowEvent,
	QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from clairechan.config import BUBBLE_HEIGHTS, BUBBLE_WIDTHS, frame_interval_ms
from clairechan.overlay import skin as skins
from clairechan.overlay.bubble import TEXT_HEIGHT, TOP_MARGIN, WIDTH as BUBBLE_WIDTH, Bubble, tallest
from clairechan.overlay.effects import ACCENT, Shard, Spark, burst, flutter, glow, halo, mote, overshoot, shards, silhouette
from clairechan.parts import part
from clairechan.report import Report
from clairechan.voice.speech import Vowels

# Constants
SPRITE_HEIGHT: int = 400
""" Display height of the sprites, which all share one canvas with her eyes on the same pixels. """
SPRITE_TOP: int = 24
FACE_Y: float = 0.49
""" Vertical position of the face center in the sprites, as a fraction of the sprite height. """
BUBBLE_BOTTOM: float = SPRITE_TOP + FACE_Y * SPRITE_HEIGHT - 26
""" Where her bubble's bottom edge stands, in her own coordinates: just above her hands, so that it grows upward from there. """
PILL_SIZE: int = 64
LONG_PRESS_MS: int = 200
CLICK_SLOP: int = 6
""" Pixels the cursor may travel during a press that still counts as a click. """

PILL_SPIN_DEG_S: float = 270.0
""" Degrees per second of the pill's arc, whatever the refresh rate of its screen. """
WHEEL_STEP: float = 40.0
""" Pixels of text one notch of the mouse wheel scrolls. """
READ_S: float = 3.0
""" How long the end of a text stays still under the wheel before she leaves. """
MOUTHS: dict[str, str] = {"a": "wide", "i": "open", "u": "o", "e": "open", "o": "o"}
""" The open mouth of each vowel her voice says, `open` where a pose lacks it. Any other sound, such as a pause or "n", closes it. """
CELEBRATIONS: frozenset[str] = frozenset({"happy", "present", "thanks"})
""" Expressions she greets with a burst of sparks. """
FRAME_MS: int = 16
CROSSFADE_S: float = 0.18
POP_S: float = 0.45
BREATH_S: float = 3.8
""" Period of her breathing, a slight swell of the sprite from its bottom edge. """
MOTE_EVERY_S: float = 0.7
VANISHES: dict[str, float] = {"pixels": 1.0, "lights": 2.0, "crt": 0.5}
""" The ways she leaves, one picked at random each time, and how many seconds each takes. """
SHARD_SIZE: int = 8
SHARD_LIFE: float = 0.4
""" Fraction of `VANISHES["pixels"]` a square takes to fly off and fade once it has left. """
LIGHTS_UNTIL: float = 0.35
""" Fraction of `VANISHES["lights"]` she takes to turn into sparks, which then live out the rest of it. """
CRT_SQUASH: float = 0.5
""" Fraction of `VANISHES["crt"]` she takes to flatten into a line, which then shrinks to a dot. """
CHIME_RATE: int = 44100


# Classes
@stp.inheritable
class Avatar(QWidget):
	fps: str = "VSync"
	""" Frame rate she is drawn at, one of `FPS_CHOICES`. """
	clicked = Signal()
	closed = Signal()
	""" The cross of her bubble was clicked. """
	hidden = Signal()
	""" The dash of her bubble was clicked. """
	read = Signal()
	""" The text was scrolled to its end, left there for `READ_S`, and her voice is done. """
	reskinned = Signal()
	""" She wears another skin, which her pill and her tray icon follow. """

	def __init__(
		self, zoom: float = 1.0, text_zoom: float = 1.0, bubble_width: int = BUBBLE_WIDTH, bubble_height: int = TEXT_HEIGHT,
	) -> None:
		""" The overlay, with her drawn `zoom` times and her bubble `text_zoom` times their default size,
		the bubble taking `bubble_width` pixels left of her and scrolling past `bubble_height` pixels of text, before `text_zoom`.
		"""
		super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.Tool)
		self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
		self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
		self.settings = QSettings("ClaireChan", "overlay")
		self.bubble_size = (bubble_width, bubble_height)
		""" The width and height asked for her bubble, which `lay_out` narrows to fit the screen she stands on. """
		self.bubble = part("bubble", Bubble)(bubble_width, bubble_height)
		self.skin = skins.current()
		self.lay_out(zoom, text_zoom)
		# Her window had no size to tell the screen she stands on until laid out once
		if self.misfits():
			self.lay_out(zoom, text_zoom)
		self.expression = "idle"
		self.frame = "idle"
		self.clock = QElapsedTimer()
		self.clock.start()
		self.speech: tuple[float, Vowels] | None = None
		""" When her voice started the line it is saying, and its vowels. """
		self.previous_frame = ""
		""" Frame fading out under `frame` for `CROSSFADE_S` after `changed_at`. """
		self.changed_at = -1.0
		self.popped_at = -1.0
		self.vanishing = ""
		""" How she is leaving, a key of `VANISHES`, empty while she stays. """
		self.vanished_at = 0.0
		self.shards: list[Shard] = []
		self.silhouette = QPixmap()
		self.sparks: list[Spark] = []
		self.next_mote = 0.0
		self.last_tick = 0.0
		self.press_offset: QPoint | None = None
		self.press_origin = QPoint()
		self.dragging = False

		self.motion = QPropertyAnimation(self, b"pos")
		self.fade = QPropertyAnimation(self, b"windowOpacity")
		self.slide = QParallelAnimationGroup(self)
		self.fade.setEndValue(1.0)
		for animation in (self.motion, self.fade):
			animation.setDuration(260)
			animation.setEasingCurve(QEasingCurve.Type.OutCubic)
			self.slide.addAnimation(animation)

		self.long_press = QTimer(self)
		self.long_press.setSingleShot(True)
		self.long_press.setInterval(LONG_PRESS_MS)
		self.long_press.timeout.connect(self.start_drag)
		self.blink = QTimer(self)
		self.blink.setSingleShot(True)
		self.blink.timeout.connect(self.close_eyes)
		self.ticker = QTimer(self)
		self.ticker.setInterval(FRAME_MS)
		self.ticker.timeout.connect(self.tick)
		self.schedule_blink()

	@stp.overridable
	def lay_out(self, zoom: float, text_zoom: float) -> None:
		self.zoom = zoom
		self.text_zoom = text_zoom
		# Pixmaps hold as many pixels as they cover once zoomed, so they stay sharp
		ratio = QGuiApplication.primaryScreen().devicePixelRatio() * zoom
		self.sprites: dict[str, QPixmap] = {}
		for path in self.skin.path.glob("*.png"):
			pixmap = QPixmap(str(path)).scaledToHeight(round(SPRITE_HEIGHT * ratio), Qt.TransformationMode.SmoothTransformation)
			pixmap.setDevicePixelRatio(ratio)
			self.sprites[path.stem] = pixmap
		self.sprite_width = round(self.sprites["idle"].width() / ratio)
		self.bubble.set_size(*self.fitted_bubble(zoom, text_zoom))
		# In her own coordinates, which `zoom` scales: the bubble, scaled apart, overlaps her by a third of her width
		self.sprite_left = max(0.0, text_zoom * self.bubble.width / zoom - 0.3 * self.sprite_width)
		self.halo = glow(round(0.75 * self.sprite_width), round(0.7 * SPRITE_HEIGHT), ratio)
		height = zoom * (SPRITE_TOP + SPRITE_HEIGHT)
		self.headroom = max(0, math.ceil(text_zoom * (TOP_MARGIN + self.bubble.tallest) - self.bubble_floor(zoom, text_zoom)))
		""" Window pixels above her, for a bubble taller than the room above her hands, so that it grows upward. """
		self.resize(round(zoom * (self.sprite_left + self.sprite_width)), round(height) + self.headroom)

	def bubble_floor(self, zoom: float, text_zoom: float) -> float:
		""" Window pixels, below the headroom, her bubble may reach down to: as low as a bubble of the default height does. """
		height = zoom * (SPRITE_TOP + SPRITE_HEIGHT)
		return min(height, max(zoom * BUBBLE_BOTTOM, text_zoom * (TOP_MARGIN + tallest(TEXT_HEIGHT))))

	def fitted_bubble(self, zoom: float, text_zoom: float) -> tuple[int, int]:
		""" `bubble_size`, narrowed so that her window fits the available area of the screen she stands on. """
		area = self.room()
		widest = (area.width() - 0.7 * zoom * self.sprite_width) / text_zoom
		highest = (area.height() - zoom * (SPRITE_TOP + SPRITE_HEIGHT) + self.bubble_floor(zoom, text_zoom)) / text_zoom
		width, height = self.bubble_size
		fitted_width = max(BUBBLE_WIDTHS[0], min(width, math.floor(widest)))
		return fitted_width, max(BUBBLE_HEIGHTS[0], min(height, math.floor(highest - tallest(0) - TOP_MARGIN)))

	def misfits(self) -> bool:
		""" Whether the screen she stands on gives her bubble another size than it has. """
		return self.fitted_bubble(self.zoom, self.text_zoom) != (self.bubble.width, self.bubble.text_height)

	def room(self) -> QRect:
		""" The available area of the screen holding the bottom-right corner of the place she was dropped, else of the main screen. """
		saved = self.settings.value("pos")
		screen = QGuiApplication.screenAt(saved + QPoint(self.width() - 1, self.height() - 1)) if isinstance(saved, QPoint) else None
		return (screen or QGuiApplication.primaryScreen()).availableGeometry()

	def set_fps(self, fps: str) -> None:
		self.fps = fps
		if self.ticker.isActive():
			self.ticker.setInterval(frame_interval_ms(fps, self.screen().refreshRate()))

	def set_zoom(self, zoom: float, text_zoom: float) -> None:
		""" Lays her and her bubble out again, her bottom-right corner staying where she was dropped. """
		before = self.size()
		self.lay_out(zoom, text_zoom)
		saved = self.settings.value("pos")
		if isinstance(saved, QPoint):
			self.settings.setValue("pos", saved + QPoint(before.width() - self.width(), before.height() - self.height()))
		if self.isVisible():
			self.move(self.home())

	def set_skin(self, id: str) -> None:
		""" Has her wear the skin called `id`, the default one when it is missing or broken, in the pose she holds. """
		self.skin = skins.use(id)
		self.previous_frame = ""
		self.set_zoom(self.zoom, self.text_zoom)
		self.update()
		self.reskinned.emit()

	def sprite(self, frame: str) -> QPixmap:
		""" The sprite of `frame`, or of the pose it derives from when the skin lacks it. """
		return self.sprites[self.skin.sprite(frame)]

	def set_bubble_size(self, width: int, height: int) -> None:
		""" Gives her bubble `width` and `height`, as the constructor takes them, her bottom-right corner staying put. """
		self.bubble_size = (width, height)
		self.set_zoom(self.zoom, self.text_zoom)

	def set_expression(self, expression: str, *, talking: bool = False, bubble: str | Report = "") -> None:
		now = self.now()
		self.speech = None
		if expression != self.expression:
			self.previous_frame = self.frame
			self.changed_at = now
			if expression in CELEBRATIONS and self.isVisible():
				self.sparks += burst(self.face_center(), now, count=18)
		self.expression = expression
		mouths = self.skin.talk.get(expression)
		if not talking or not mouths:
			self.frame = expression
		elif self.frame not in mouths:
			self.frame = random.choice(mouths)
		self.bubble.say(bubble, now)
		self.update()

	def speak(self, vowels: Vowels) -> None:
		""" Moves her mouth on the vowels of the line her voice starts saying, in a pose that can talk. """
		if self.expression not in self.skin.talk:
			self.set_expression("idle", bubble=self.bubble.source)
		self.speech = (self.now(), vowels)

	def pop_in(self) -> None:
		self.vanishing = ""
		if not self.isVisible():
			self.setWindowOpacity(0)
			self.move(self.home() + QPoint(0, 40))
			self.popped_at = self.now()
			self.sparks = burst(self.face_center(), self.popped_at, count=14)
			self.show()
		self.slide.stop()
		self.motion.setEndValue(self.home())
		self.slide.start()

	def pop_out(self) -> None:
		if not self.isVisible() or self.vanishing:
			return
		self.slide.stop()
		self.vanishing = random.choice(list(VANISHES))
		self.vanished_at = self.now()
		sprite = self.sprite(self.frame)
		self.shards = shards(sprite, SHARD_SIZE)
		self.silhouette = silhouette(sprite)

	def home(self) -> QPoint:
		""" Where she stands: where she was last dropped while that screen is plugged in, else the main screen's bottom-right corner.

		The fallback is never saved, so she goes back to the other screen as soon as it returns.
		"""
		if self.dragging:
			return self.pos()
		saved = self.settings.value("pos")
		if isinstance(saved, QPoint) and QGuiApplication.screenAt(saved + self.rect().center()):
			return saved
		area = QGuiApplication.primaryScreen().availableGeometry()
		return QPoint(area.right() - self.width(), area.bottom() - self.height())

	def move_to_screen(self, number: int) -> None:
		""" Has her stand in the bottom-right corner of the screen `number`, counted from 1, from now on, her pill next to her. """
		area = QGuiApplication.screens()[number - 1].availableGeometry()
		self.settings.setValue("pos", QPoint(area.right() - self.width(), area.bottom() - self.height()))
		self.settings.remove("pill_pos")
		if self.misfits():
			self.lay_out(self.zoom, self.text_zoom)
			self.settings.setValue("pos", QPoint(area.right() - self.width(), area.bottom() - self.height()))
		if self.isVisible():
			self.slide.stop()
			self.motion.setEndValue(self.home())
			self.slide.start()

	def screen_number(self) -> int:
		""" The screen she stands on, counted from 1. """
		screens = QGuiApplication.screens()
		standing = QGuiApplication.screenAt(self.home() + self.rect().center())
		return screens.index(standing) + 1 if standing in screens else 1

	def schedule_blink(self) -> None:
		self.blink.start(random.randint(2500, 6000))

	def close_eyes(self) -> None:
		blink = f"{self.expression}_blink"
		if self.frame == self.expression and blink in self.sprites:
			self.frame = blink
			self.update()
			QTimer.singleShot(130, self.open_eyes)
		self.schedule_blink()

	def open_eyes(self) -> None:
		if self.frame.endswith("_blink"):
			self.frame = self.expression
			self.update()

	def now(self) -> float:
		return self.clock.elapsed() / 1000

	def face_center(self) -> QPointF:
		return QPointF(self.sprite_left + self.sprite_width / 2, SPRITE_TOP + FACE_Y * SPRITE_HEIGHT)

	@override
	def showEvent(self, event: QShowEvent) -> None:
		self.last_tick = self.now()
		self.ticker.setTimerType(Qt.TimerType.PreciseTimer)
		self.ticker.setInterval(frame_interval_ms(self.fps, self.screen().refreshRate()))
		self.ticker.start()

	@override
	def hideEvent(self, event: QHideEvent) -> None:
		self.ticker.stop()
		self.sparks.clear()
		self.vanishing = ""
		self.stop_drag()

	def tick(self) -> None:
		now = self.now()
		self.bubble.type(now - self.last_tick)
		self.last_tick = now
		if self.speech:
			self.move_mouth(now - self.speech[0], self.speech[1])
		elif (since := self.bubble.read_since) is not None and now - since >= READ_S:
			self.bubble.read_since = None
			self.read.emit()
		if now >= self.next_mote:
			left, top = self.sprite_left + 0.2 * self.sprite_width, SPRITE_TOP + 0.15 * SPRITE_HEIGHT
			self.sparks.append(mote(QRectF(left, top, 0.6 * self.sprite_width, 0.6 * SPRITE_HEIGHT), now))
			self.next_mote = now + MOTE_EVERY_S
		self.sparks = [spark for spark in self.sparks if spark.alive(now)]
		if self.vanishing:
			self.vanish_step(now)
		self.update()

	def vanish_step(self, now: float) -> None:
		""" Hides her once she is gone, and while she turns into lights, lets sparks off her. """
		progress = (now - self.vanished_at) / VANISHES[self.vanishing]
		if progress >= 1:
			self.hide()
		elif self.vanishing == "lights" and progress < LIGHTS_UNTIL:
			origin = QPointF(self.sprite_left + SHARD_SIZE / 2, SPRITE_TOP + SHARD_SIZE / 2)
			sources = random.sample(self.shards, 4)
			self.sparks += [flutter(origin + QPointF(shard.x, shard.y), self.face_center(), now) for shard in sources]

	def move_mouth(self, said: float, vowels: Vowels) -> None:
		""" Her mouth on the vowel said `said` seconds into the line, closed once the line is over. """
		vowel = next((vowel for at, vowel in reversed(vowels) if at <= said), "")
		if said >= vowels[-1][0]:
			self.speech = None
		shape = MOUTHS.get(vowel)
		mouth = f"{self.expression}_talk_{shape}"
		self.frame = (mouth if mouth in self.sprites else f"{self.expression}_talk_open") if shape else self.expression

	@override
	def paintEvent(self, event: QPaintEvent) -> None:
		painter = QPainter(self)
		painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
		painter.save()
		painter.translate(0, self.headroom)
		painter.scale(self.zoom, self.zoom)
		now = self.now()
		breath = math.sin(2 * math.pi * now / BREATH_S)
		progress = min(1.0, (now - self.vanished_at) / VANISHES[self.vanishing]) if self.vanishing else 0.0
		painter.setOpacity((0.8 + 0.2 * breath) * (1 - progress))
		center = self.face_center() + QPointF(0, 0.1 * SPRITE_HEIGHT)
		painter.drawPixmap(center - QPointF(self.halo.width(), self.halo.height()) / (2 * self.halo.devicePixelRatio()), self.halo)
		painter.setOpacity(1)
		if self.vanishing:
			self.paint_vanish(painter, progress)
		else:
			self.paint_sprite(painter, now, breath)
		for spark in self.sparks:
			spark.paint(painter, now)
		painter.restore()

		if self.bubble.text and not self.vanishing:
			painter.scale(self.text_zoom, self.text_zoom)
			# Growing upward from just above her hands keeps the finger of `thinking` and the wave of `hello` in sight
			bottom = self.headroom + self.zoom * BUBBLE_BOTTOM
			self.bubble.paint(painter, now, bottom=bottom / self.text_zoom)

	def paint_sprite(self, painter: QPainter, now: float, breath: float) -> None:
		""" The sprite popping up from its bottom edge, breathing, and fading in over the previous frame after a change. """
		scale = (0.92 + 0.08 * overshoot(min(1.0, (now - self.popped_at) / POP_S))) * (1 + 0.006 * breath)
		anchor = QPointF(self.sprite_left + self.sprite_width / 2, SPRITE_TOP + SPRITE_HEIGHT)
		painter.save()
		painter.translate(anchor)
		painter.scale(scale, scale)
		painter.translate(-anchor)
		top_left = QPointF(self.sprite_left, SPRITE_TOP)
		fade = min(1.0, (now - self.changed_at) / CROSSFADE_S)
		if fade < 1 and self.previous_frame:
			painter.setOpacity(1 - fade * fade)
			painter.drawPixmap(top_left, self.sprite(self.previous_frame))
			painter.setOpacity(fade)
		painter.drawPixmap(top_left, self.sprite(self.frame))
		painter.restore()

	def paint_vanish(self, painter: QPainter, progress: float) -> None:
		sprite = self.sprite(self.frame)
		origin = QPointF(self.sprite_left, SPRITE_TOP)
		match self.vanishing:
			case "pixels":
				side = SHARD_SIZE
				half = side / 2
				ratio = sprite.devicePixelRatio()
				intact = QPainterPath()
				for shard in self.shards:
					flight = (progress - shard.delay) / SHARD_LIFE
					if flight <= 0:
						intact.addRect(QRectF(origin + QPointF(shard.x, shard.y), QSizeF(side, side)))
					elif flight < 1:
						painter.save()
						painter.translate(origin + QPointF(shard.x + half + shard.dx * flight, shard.y + half + shard.dy * flight))
						painter.rotate(shard.spin * flight)
						painter.scale(1 - 0.5 * flight, 1 - 0.5 * flight)
						painter.setOpacity(1 - flight)
						source = QRectF(shard.x * ratio, shard.y * ratio, side * ratio, side * ratio)
						painter.drawPixmap(QRectF(-half, -half, side, side), sprite, source)
						painter.restore()
				painter.setClipPath(intact)
				painter.drawPixmap(origin, sprite)
				painter.setClipping(False)
			case "lights":
				painter.setOpacity(max(0.0, 1 - progress / LIGHTS_UNTIL))
				painter.drawPixmap(origin, sprite)
			case _:
				squash = min(1.0, progress / CRT_SQUASH)
				shrink = max(0.0, (progress - CRT_SQUASH) / (1 - CRT_SQUASH))
				left, right = min(shard.x for shard in self.shards), max(shard.x for shard in self.shards) + SHARD_SIZE
				center = origin + QPointF((left + right) / 2, SPRITE_HEIGHT / 2)
				width = (right - left) * (1 + 0.05 * squash)
				if squash < 1:
					painter.save()
					painter.translate(center)
					painter.scale(1 + 0.05 * squash, 1 - squash**3)
					painter.translate(-center)
					painter.drawPixmap(origin, sprite)
					painter.setOpacity(squash)
					painter.drawPixmap(origin, self.silhouette)
					painter.restore()
				line = QRectF(0, 0, max(6.0, width * (1 - shrink) ** 3), 4)
				line.moveCenter(center)
				painter.setOpacity(squash**2 * (1 - shrink**4))
				painter.drawPixmap(line.adjusted(-30, -18, 30, 18), halo(QColor(255, 255, 255).rgb()), QRectF(0, 0, 64, 64))
				painter.setPen(Qt.PenStyle.NoPen)
				painter.setBrush(Qt.GlobalColor.white)
				painter.drawRoundedRect(line, 2, 2)

	@override
	def wheelEvent(self, event: QWheelEvent) -> None:
		self.bubble.scroll(-event.angleDelta().y() / 120 * WHEEL_STEP / self.text_zoom, self.now())

	@override
	def mousePressEvent(self, event: QMouseEvent) -> None:
		self.press_origin = event.globalPosition().toPoint()
		self.press_offset = self.press_origin - self.pos()
		self.long_press.start()

	@override
	def mouseMoveEvent(self, event: QMouseEvent) -> None:
		cursor = event.globalPosition().toPoint()
		if self.dragging and self.press_offset is not None:
			self.move(cursor - self.press_offset)
		elif self.long_press.isActive() and (cursor - self.press_origin).manhattanLength() > CLICK_SLOP:
			self.long_press.stop()

	@override
	def mouseReleaseEvent(self, event: QMouseEvent) -> None:
		if self.long_press.isActive():
			self.long_press.stop()
			point = event.position() / self.text_zoom
			button = next((name for name, box in self.bubble.buttons.items() if box.contains(point)), None)
			signals = {"close": self.closed, "hide": self.hidden}
			if self.bubble.text and (link := self.bubble.link_at(point)):
				QDesktopServices.openUrl(QUrl(link))
			else:
				(signals[button] if button and self.bubble.text else self.clicked).emit()
		elif self.dragging:
			self.stop_drag()
			self.settings.setValue("pos", self.pos())
			# Laid out again only when the screen she was dropped on calls for it, as that reads all her sprites
			if self.misfits():
				self.set_zoom(self.zoom, self.text_zoom)
		self.press_offset = None

	def start_drag(self) -> None:
		self.dragging = True
		self.setCursor(Qt.CursorShape.ClosedHandCursor)

	def stop_drag(self) -> None:
		self.long_press.stop()
		self.dragging = False
		self.unsetCursor()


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
		self.face = face(round(PILL_SIZE * zoom))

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
		rim.setColorAt(0, QColor(255, 220, 180))
		rim.setColorAt(1, QColor(158, 62, 28))
		painter.setPen(QPen(QBrush(rim), 4))
		painter.drawEllipse(ring)
		# A comet: bright at the head of the arc, fading out along its tail
		sweep = QConicalGradient(ring.center(), self.angle)
		sweep.setColorAt(0, QColor(255, 226, 190))
		sweep.setColorAt(0.12, ACCENT)
		sweep.setColorAt(0.31, QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 0))
		painter.setPen(QPen(QBrush(sweep), 4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
		painter.drawArc(ring, round(self.angle * 16), 110 * 16)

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
def face(size: int, skin: skins.Skin | None = None) -> QPixmap:
	""" Her face cropped from `idle` of `skin`, the one she wears by default, `size` device-independent pixels wide. """
	skin = skin or skins.current()
	ratio = QGuiApplication.primaryScreen().devicePixelRatio()
	pixels = round(size * ratio)
	cropped = QPixmap(str(skin.path / "idle.png")).copy(skin.face)
	pixmap = cropped.scaled(pixels, pixels, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	pixmap.setDevicePixelRatio(ratio)
	return pixmap


def chime(*notes: float) -> None:
	""" Plays the bell of the notes without blocking. """
	sd.play(bell(*notes), CHIME_RATE)


def bell(*notes: float) -> np.ndarray[tuple[int], np.dtype[np.float32]]:
	""" A short bell arpeggio of the given frequencies in Hz, sampled at `CHIME_RATE`. """
	t = np.arange(int(0.4 * CHIME_RATE)) / CHIME_RATE
	step = int(0.08 * CHIME_RATE)
	wave = np.zeros(step * (len(notes) - 1) + len(t), np.float32)
	for i, note in enumerate(notes):
		wave[i * step:i * step + len(t)] += np.sin(2 * np.pi * note * t) * np.exp(-8 * t)
	return 0.15 * wave

