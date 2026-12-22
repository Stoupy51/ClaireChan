""" The ways she leaves: her sprite flying off in squares, turning into lights, or squashed like an old screen. """
# Imports
from collections.abc import Sequence

from PySide6.QtCore import QPointF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPixmap

from clairechan.face.effects import Shard, halo

# Constants
VANISHES: dict[str, float] = {"pixels": 1.0, "lights": 2.0, "crt": 0.5}
""" The ways she leaves, one picked at random each time, and how many seconds each takes. """
SHARD_SIZE: int = 8
SHARD_LIFE: float = 0.4
""" Fraction of `VANISHES["pixels"]` a square takes to fly off and fade once it has left. """
LIGHTS_UNTIL: float = 0.35
""" Fraction of `VANISHES["lights"]` she takes to turn into sparks, which then live out the rest of it. """
CRT_SQUASH: float = 0.5
""" Fraction of `VANISHES["crt"]` she takes to flatten into a line, which then shrinks to a dot. """


# Functions
def paint_vanish(
	painter: QPainter, way: str, progress: float, *, sprite: QPixmap, origin: QPointF, shards: Sequence[Shard], silhouette: QPixmap,
) -> None:
	""" Her `sprite`, drawn from `origin`, `progress` of the way through leaving, from 0 to 1. """
	match way:
		case "pixels":
			paint_pixels(painter, progress, sprite, origin, shards)
		case "lights":
			painter.setOpacity(max(0.0, 1 - progress / LIGHTS_UNTIL))
			painter.drawPixmap(origin, sprite)
		case _:
			paint_crt(painter, progress, sprite=sprite, origin=origin, shards=shards, silhouette=silhouette)


def paint_pixels(painter: QPainter, progress: float, sprite: QPixmap, origin: QPointF, shards: Sequence[Shard]) -> None:
	side = SHARD_SIZE
	half = side / 2
	ratio = sprite.devicePixelRatio()
	intact = QPainterPath()
	for shard in shards:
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


def paint_crt(
	painter: QPainter, progress: float, *, sprite: QPixmap, origin: QPointF, shards: Sequence[Shard], silhouette: QPixmap,
) -> None:
	squash = min(1.0, progress / CRT_SQUASH)
	shrink = max(0.0, (progress - CRT_SQUASH) / (1 - CRT_SQUASH))
	left, right = min(shard.x for shard in shards), max(shard.x for shard in shards) + SHARD_SIZE
	center = origin + QPointF((left + right) / 2, sprite.height() / sprite.devicePixelRatio() / 2)
	width = (right - left) * (1 + 0.05 * squash)
	if squash < 1:
		painter.save()
		painter.translate(center)
		painter.scale(1 + 0.05 * squash, 1 - squash**3)
		painter.translate(-center)
		painter.drawPixmap(origin, sprite)
		painter.setOpacity(squash)
		painter.drawPixmap(origin, silhouette)
		painter.restore()
	line = QRectF(0, 0, max(6.0, width * (1 - shrink) ** 3), 4)
	line.moveCenter(center)
	painter.setOpacity(squash**2 * (1 - shrink**4))
	painter.drawPixmap(line.adjusted(-30, -18, 30, 18), halo(QColor(255, 255, 255).rgb()), QRectF(0, 0, 64, 64))
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(Qt.GlobalColor.white)
	painter.drawRoundedRect(line, 2, 2)

