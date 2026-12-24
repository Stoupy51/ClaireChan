""" Claire on screen: the sprite overlay with her speech bubble, the pill she shrinks to during long tasks, and her chimes.

A click on her or on the pill opens the Remote Control session, or lists the conversations without Remote Control.
A long press on either lets you drag her somewhere else, and a right click on the pill opens the menu of her tray icon.
"""
# Imports
import math
import random
from typing import override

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
	Qt,
	QTimer,
	QUrl,
	Signal,
)
from PySide6.QtGui import (
	QDesktopServices,
	QGuiApplication,
	QHideEvent,
	QMouseEvent,
	QPainter,
	QPaintEvent,
	QPixmap,
	QShowEvent,
	QWheelEvent,
)
from PySide6.QtWidgets import QWidget

from clairechan.config import BUBBLE_HEIGHTS, BUBBLE_WIDTHS, frame_interval_ms
from clairechan.face import sounds
from clairechan.face.actions.report import Report
from clairechan.face.avatar.vanish import LIGHTS_UNTIL, SHARD_SIZE, VANISHES, paint_vanish
from clairechan.face.bubble import TEXT_HEIGHT, TOP_MARGIN, WIDTH as BUBBLE_WIDTH, Bubble, tallest
from clairechan.face.effects import Scene, Shard, Spark, burst, crossfaded, flutter, glow, mote, overshoot, shards, silhouette
from clairechan.modules import skins
from clairechan.parts import part
from clairechan.voice.engines.base import Vowels

# Constants
SPRITE_HEIGHT: int = 400
""" Display height of the sprites, which all share one canvas with her eyes on the same pixels. """
SPRITE_TOP: int = 24
FACE_Y: float = 0.49
""" Vertical position of the face center in the sprites, as a fraction of the sprite height. """
BUBBLE_BOTTOM: float = SPRITE_TOP + FACE_Y * SPRITE_HEIGHT - 26
""" Where her bubble's bottom edge stands, in her own coordinates: just above her hands, so that it grows upward from there. """
LONG_PRESS_MS: int = 200
CLICK_SLOP: int = 6
""" Pixels the cursor may travel during a press that still counts as a click. """
HEARD_LINK: str = "clairechan:heard"
""" The link of the mark of a request Haiku corrected, which shows what Whisper wrote of it instead of opening anything. """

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
	chosen = Signal(object)
	""" A button under her bubble's text was clicked: what it picks (`bubble.choices.Picked`). """
	heard_marked = Signal()
	""" The mark of a request Haiku corrected was clicked (`HEARD_LINK`). """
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
		self.expression = self.pose = self.frame = "idle"
		""" What she expresses, the variant of it she shows, and the sprite on screen: that variant, its blink or a mouth of it. """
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
		self.scene: Scene | None = None
		""" What is drawn around her until she shows something else. """
		self.shards: list[Shard] = []
		self.silhouette = QPixmap()
		self.sparks: list[Spark] = []
		self.next_mote = 0.0
		self.last_tick = 0.0
		self.press_offset: QPoint | None = None
		self.press_origin = QPoint()
		self.dragging = False
		self.setMouseTracking(True)

		self.motion = QPropertyAnimation(self, b"pos")
		self.fade = QPropertyAnimation(self, b"windowOpacity")
		self.slide = QParallelAnimationGroup(self)
		self.fade.setEndValue(1.0)
		for animation in (self.motion, self.fade):
			animation.setDuration(260)
			animation.setEasingCurve(QEasingCurve.Type.OutCubic)
			self.slide.addAnimation(animation)

		self.long_press = QTimer(self, singleShot=True, interval=LONG_PRESS_MS)
		self.long_press.timeout.connect(self.start_drag)
		self.blink = QTimer(self, singleShot=True)
		self.blink.timeout.connect(self.close_eyes)
		self.ticker = QTimer(self, interval=FRAME_MS)
		self.ticker.timeout.connect(self.tick)
		self.schedule_blink()

	@stp.overridable
	def lay_out(self, zoom: float, text_zoom: float) -> None:
		self.zoom = zoom
		self.text_zoom = text_zoom
		# Sprites hold twice the pixels she covers: her breath draws her between two pixels, which blurs a sprite of the size it covers
		ratio = QGuiApplication.primaryScreen().devicePixelRatio() * zoom
		self.sprites: dict[str, QPixmap] = {}
		for path in self.skin.path.glob("*.png"):
			pixmap = QPixmap(str(path)).scaledToHeight(round(2 * SPRITE_HEIGHT * ratio), Qt.TransformationMode.SmoothTransformation)
			pixmap.setDevicePixelRatio(2 * ratio)
			self.sprites[path.stem] = pixmap
		self.sprite_width = round(self.sprites["idle"].deviceIndependentSize().width())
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
			self.pose = self.skin.pick(expression)
			if expression in CELEBRATIONS and self.isVisible():
				self.sparks += burst(self.face_center(), now, count=18)
		self.expression = expression
		mouths = self.skin.talk.get(self.pose)
		if not talking or not mouths:
			self.frame = self.pose
		elif self.frame not in mouths:
			self.frame = random.choice(mouths)
		self.bubble.say(bubble, now)
		self.update()

	def speak(self, vowels: Vowels) -> None:
		""" Moves her mouth on the vowels of the line her voice starts saying, in a pose that can talk. """
		if self.pose not in self.skin.talk:
			self.set_expression("idle", bubble=self.bubble.source)
			self.pose = self.frame = "idle"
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
		blink = f"{self.pose}_blink"
		if self.frame == self.pose and blink in self.sprites:
			self.frame = blink
			self.update()
			QTimer.singleShot(130, self.open_eyes)
		self.schedule_blink()

	def open_eyes(self) -> None:
		if self.frame.endswith("_blink"):
			self.frame = self.pose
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
		mouth = f"{self.pose}_talk_{shape}"
		self.frame = (mouth if mouth in self.sprites else f"{self.pose}_talk_open") if shape else self.pose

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

		head = self.face_center()
		if self.scene:
			painter.setOpacity(1 - progress)
			self.scene.behind(painter, now, head)
			painter.setOpacity(1)

		if self.vanishing:
			paint_vanish(
				painter, self.vanishing, progress, sprite=self.sprite(self.frame),
				origin=QPointF(self.sprite_left, SPRITE_TOP), shards=self.shards, silhouette=self.silhouette,
			)
		else:
			self.paint_sprite(painter, now, breath)

		if self.scene:
			painter.setOpacity(1 - progress)
			self.scene.front(painter, now, head)
			painter.setOpacity(1)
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
		fade = min(1.0, (now - self.changed_at) / CROSSFADE_S)
		sprite = self.sprite(self.frame)
		if fade < 1 and self.previous_frame:
			sprite = crossfaded(self.sprite(self.previous_frame), sprite, fade)
		painter.drawPixmap(QPointF(self.sprite_left, SPRITE_TOP), sprite)
		painter.restore()

	@override
	def wheelEvent(self, event: QWheelEvent) -> None:
		self.bubble.scroll(-event.angleDelta().y() / 120 * WHEEL_STEP / self.text_zoom, self.now())

	@override
	def mousePressEvent(self, event: QMouseEvent) -> None:
		self.press_origin = event.globalPosition().toPoint()
		self.press_offset = self.press_origin - self.pos()
		self.long_press.start()

	@override
	def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
		""" Drops the second press of a double click, which would answer the question or the request the first one brought up. """

	@override
	def mouseMoveEvent(self, event: QMouseEvent) -> None:
		cursor = event.globalPosition().toPoint()
		if self.dragging and self.press_offset is not None:
			self.move(cursor - self.press_offset)
		elif self.long_press.isActive() and (cursor - self.press_origin).manhattanLength() > CLICK_SLOP:
			self.long_press.stop()
		elif not event.buttons():
			over = self.bubble.hover(event.position() / self.text_zoom)
			self.setCursor(Qt.CursorShape.PointingHandCursor if over else Qt.CursorShape.ArrowCursor)

	@override
	def mouseReleaseEvent(self, event: QMouseEvent) -> None:
		if self.long_press.isActive():
			self.long_press.stop()
			point = event.position() / self.text_zoom
			button = next((name for name, box in self.bubble.buttons.items() if box.contains(point)), None)
			signals = {"close": self.closed, "hide": self.hidden}
			link = self.bubble.link_at(point) if self.bubble.text else ""
			if picked := self.bubble.choice_at(point):
				self.chosen.emit(picked)
			elif link == HEARD_LINK:
				self.heard_marked.emit()
			elif link:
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


# Functions
def face(size: int, skin: skins.Skin | None = None, pose: str = "idle") -> QPixmap:
	""" Her face cropped from `pose` of `skin`, the one she wears by default, `size` device-independent pixels wide. """
	skin = skin or skins.current()
	ratio = QGuiApplication.primaryScreen().devicePixelRatio()
	pixels = round(size * ratio)
	cropped = QPixmap(str(skin.path / f"{skin.sprite(pose)}.png")).copy(skin.face)
	pixmap = cropped.scaled(pixels, pixels, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)
	pixmap.setDevicePixelRatio(ratio)
	return pixmap


def chime(cue: str) -> None:
	""" Rings the sound of her pack for `cue`, one of `sounds.CUES`, without blocking. """
	sound = sounds.current().sounds[cue]
	sd.play(sound.samples, sound.rate)

