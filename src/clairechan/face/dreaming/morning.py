""" The morning after her dream: a sunrise behind her, and what the user keeps flying into her head. """
# Imports
import math
from dataclasses import dataclass

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QPainter, QRadialGradient

from clairechan.face.dreaming.night import clamped, eased, paint_card
from clairechan.face.effects import halo

# Constants
RISE_S: float = 2.0
FLIGHT_S: float = 1.4
""" How long a kept card takes from the bubble into her head. """


# Classes
@dataclass(frozen=True)
class Dawn:
	""" A sun rising behind her since `began` on the avatar's clock. """
	began: float

	def behind(self, painter: QPainter, now: float, head: QPointF) -> None:
		risen = eased((now - self.began) / RISE_S)
		sun = head + QPointF(0, 150 - 120 * risen)
		painter.save()
		painter.setOpacity(painter.opacity() * risen)
		painter.setPen(Qt.PenStyle.NoPen)

		# A round gradient squashed into an ellipse, so that it fades out on every side
		painter.translate(sun)
		painter.scale(1, 0.72)
		sky = QRadialGradient(QPointF(0, 0), 270)
		for stop, color in (
			(0.0, QColor(255, 222, 140, 255)), (0.3, QColor(255, 160, 100, 215)),
			(0.65, QColor(230, 100, 130, 140)), (1.0, QColor(70, 40, 110, 0)),
		):
			sky.setColorAt(stop, color)
		painter.setBrush(sky)
		painter.drawEllipse(QPointF(0, 0), 270, 270)

		painter.setBrush(QColor(255, 244, 205, 190))
		painter.drawEllipse(QPointF(0, 0), 62, 62)
		painter.restore()

	def front(self, painter: QPainter, now: float, head: QPointF) -> None:
		pass


@dataclass(frozen=True)
class Kept:
	""" The `memories` the user keeps: they appear left of her, fly into her head and fade, which glows as they land. """
	dawn: Dawn
	began: float
	memories: tuple[str, ...]

	def behind(self, painter: QPainter, now: float, head: QPointF) -> None:
		self.dawn.behind(painter, now, head)

	def front(self, painter: QPainter, now: float, head: QPointF) -> None:
		age = now - self.began
		target = head + QPointF(0, -55)
		for index, text in enumerate(self.memories[:4]):
			flight = (age - 0.12 * index) / FLIGHT_S
			if 0 < flight < 1:
				start = head + QPointF(-190, 10 + 34 * index)
				travel = clamped((flight - 0.45) / 0.43) ** 2
				opacity = clamped(flight / 0.2) * (1 - clamped((flight - 0.88) / 0.12))
				paint_card(painter, start + (target - start) * travel, text, scale=1 - 0.75 * travel, opacity=opacity)

		glow = clamped((age - FLIGHT_S * 0.88) / 1.0)
		if 0 < glow < 1:
			painter.save()
			painter.setOpacity(painter.opacity() * math.sin(math.pi * glow))
			radius = 70 + 60 * glow
			area = QRectF(target.x() - radius, target.y() - radius, 2 * radius, 2 * radius)
			for _ in range(2):
				painter.drawPixmap(area, halo(QColor(255, 230, 150).rgb()), QRectF(0, 0, 64, 64))
			painter.restore()

