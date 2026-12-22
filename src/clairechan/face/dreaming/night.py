""" Her night while she dreams: night blue around her alone, twinkling stars, a crescent moon, and the day's memories.

They rise around her as glowing cards and float there, twins merging and a useless one dissolving, the rest turning into
a constellation that streaks into her head with a flash, and it starts over.
"""
# Imports
import math
import random
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPainterPath, QPen, QRadialGradient

from clairechan.face.effects import halo, star

# Constants
CYCLE_S: float = 8.0
FALL_S: float = 1.0
""" How long the night takes to fall around her. """
SLOTS: tuple[tuple[float, float], ...] = ((-45, -172), (140, -168), (172, -100), (180, -35))
""" Where each of the four cards floats, from the middle of her face: clear of it, and of her bubble on the left. """
CARD_WIDTH: float = 150.0
GOLD: QColor = QColor(255, 224, 150)
STARS: list[tuple[float, float, float, float]] = [
	(dice.uniform(-1, 1), dice.uniform(-1, 1), dice.uniform(0.8, 2.4), dice.uniform(0, math.tau))
	for dice in [random.Random(21)] for _ in range(60)
]
""" Where each star stands in the night, from -1 to 1 across it, its size and the phase of its twinkle. """
CONSTELLATION: tuple[tuple[float, float], ...] = ((55, -172), (100, -140), (150, -160), (185, -115), (125, -100))
""" The points of the constellation, from the middle of her face. """


# Classes
@dataclass(frozen=True)
class Night:
	""" Her night as `began` on the avatar's clock, its cards naming `memories`. """
	began: float
	memories: tuple[str, ...]

	def behind(self, painter: QPainter, now: float, head: QPointF) -> None:
		fallen = eased((now - self.began) / FALL_S)
		painter.save()
		painter.setOpacity(painter.opacity() * fallen)
		paint_sky(painter, head, 0.6 + 0.4 * fallen)
		paint_stars(painter, head, now)
		paint_moon(painter, head + QPointF(-190, -148))
		painter.restore()

	def front(self, painter: QPainter, now: float, head: QPointF) -> None:
		age = (now - self.began) % CYCLE_S
		self.paint_memories(painter, age, head)
		paint_constellation(painter, age, head)

	def paint_memories(self, painter: QPainter, age: float, head: QPointF) -> None:
		""" The cards rise around her and float: the second merges into the first, the fourth dissolves, the others turn to stars. """
		for index, text in enumerate(self.memories):
			grown = eased((age - 0.3 - 0.35 * index) / 1.6)
			sway = QPointF(5 * math.sin(1.1 * age + 2.1 * index), 6 * math.sin(1.6 * age + index))
			center = QPointF(*SLOTS[index]) + QPointF(0, 60 * (1 - grown)) + sway
			scale, opacity = 0.7 + 0.3 * grown, grown

			if index == 1:
				center += (QPointF(*SLOTS[0]) - center) * eased((age - 3.0) / 0.9)
				opacity *= 1 - clamped((age - 3.5) / 0.3)
			elif index == 3:
				gone = clamped((age - 3.0) / 1.2)
				center += QPointF(20, -45) * gone
				opacity *= 1 - gone
			else:
				condensed = clamped((age - 4.2) / 0.8) ** 2
				center += (QPointF(*CONSTELLATION[index]) - center) * condensed
				scale *= 1 - 0.85 * condensed
				opacity *= 1 - clamped((age - 4.7) / 0.3)

			if opacity > 0:
				paint_card(painter, head + center, text, scale=scale, opacity=opacity)


# Functions
def clamped(value: float) -> float:
	return min(1.0, max(0.0, value))


def eased(value: float) -> float:
	""" `value` from 0 to 1, clamped, fast at first and settling.

	>>> eased(-1), eased(0.5), eased(2)
	(0.0, 0.875, 1.0)
	"""
	return 1 - (1 - clamped(value)) ** 3


def paint_sky(painter: QPainter, head: QPointF, scale: float) -> None:
	painter.save()
	painter.translate(head)
	painter.scale(scale, 0.74 * scale)
	gradient = QRadialGradient(QPointF(0, 0), 270)
	for stop, color in ((0.0, QColor(46, 66, 165, 245)), (0.6, QColor(20, 28, 84, 225)), (1.0, QColor(8, 10, 30, 0))):
		gradient.setColorAt(stop, color)
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(gradient)
	painter.drawEllipse(QPointF(0, 0), 270, 270)
	painter.restore()


def paint_stars(painter: QPainter, head: QPointF, now: float) -> None:
	painter.save()
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(255, 255, 255))
	opacity = painter.opacity()
	for x, y, size, phase in STARS:
		# Kept inside the round sky
		if x * x + y * y < 1:
			painter.setOpacity(opacity * (0.45 + 0.45 * math.sin(2 * now + phase)) * (1 - 0.6 * (x * x + y * y)))
			painter.drawEllipse(head + QPointF(230 * x, 170 * y), size / 2, size / 2)
	painter.restore()


def paint_moon(painter: QPainter, center: QPointF) -> None:
	disc = QPainterPath()
	disc.addEllipse(center, 24, 24)
	shade = QPainterPath()
	shade.addEllipse(center + QPointF(12, -8), 22, 22)
	painter.drawPixmap(QRectF(center.x() - 52, center.y() - 52, 104, 104), halo(GOLD.rgb()), QRectF(0, 0, 64, 64))
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(247, 231, 166))
	painter.drawPath(disc.subtracted(shade))


def paint_card(painter: QPainter, center: QPointF, text: str, *, scale: float, opacity: float) -> None:
	""" A small glowing card holding a memory, its text cut to fit. """
	font = QFont("Segoe UI", 9, QFont.Weight.DemiBold)
	metrics = QFontMetricsF(font)
	shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, CARD_WIDTH)
	box = QRectF(0, 0, metrics.horizontalAdvance(shown) + 20, 26)
	box.moveCenter(QPointF(0, 0))

	painter.save()
	painter.setOpacity(painter.opacity() * opacity)
	painter.translate(center)
	painter.scale(scale, scale)
	painter.drawPixmap(box.adjusted(-18, -16, 18, 16), halo(GOLD.rgb()), QRectF(0, 0, 64, 64))
	painter.setPen(QPen(QColor(255, 228, 160, 200), 1.2))
	painter.setBrush(QColor(52, 44, 58, 235))
	painter.drawRoundedRect(box, 8, 8)
	painter.setFont(font)
	painter.setPen(QColor(255, 248, 220))
	painter.drawText(box, Qt.AlignmentFlag.AlignCenter, shown)
	painter.restore()


def paint_constellation(painter: QPainter, age: float, head: QPointF) -> None:
	""" The stars link one after the other, then all streak into her head, which flashes. """
	shown = clamped((age - 4.4) / 1.2)
	pulled = clamped((age - 6.0) / 0.6) ** 2
	target = head + QPointF(0, -55)
	points = [head + QPointF(x, y) for x, y in CONSTELLATION]
	points = [point + (target - point) * pulled for point in points]
	linked = points[: 1 + int(shown * (len(points) - 1) + 1e-6)]

	painter.save()
	if shown > 0 and pulled < 1:
		painter.setPen(QPen(QColor(255, 231, 160, 190), 1.6, Qt.PenStyle.DashLine))
		painter.drawPolyline(linked)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(QColor(255, 246, 208))
		for point in linked:
			painter.drawPixmap(QRectF(point.x() - 16, point.y() - 16, 32, 32), halo(GOLD.rgb()), QRectF(0, 0, 64, 64))
			painter.drawPath(star(point, 7, angle=age))

	flash = clamped((age - 6.55) / 0.7)
	if 0 < flash < 1:
		painter.setOpacity(painter.opacity() * math.sin(math.pi * flash))
		radius = 40 + 90 * flash
		area = QRectF(target.x() - radius, target.y() - radius, 2 * radius, 2 * radius)
		for _ in range(2):
			painter.drawPixmap(area, halo(QColor(255, 244, 205).rgb()), QRectF(0, 0, 64, 64))
	painter.restore()

