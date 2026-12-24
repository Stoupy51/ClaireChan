""" How the bubble's paper is painted: its outline, shadow, rim, name tag, buttons and little marks. """
# Imports
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QBrush, QColor, QConicalGradient, QFont, QLinearGradient, QPainter, QPainterPath, QPen, QRadialGradient

from clairechan.face.effects import ACCENT, halo, star
from clairechan.face.markdown import INK

# Constants
PADDING: float = 16.0
GOLD: QColor = QColor(242, 184, 112)
ROSE: QColor = QColor(236, 138, 150)
BUTTON_RADIUS: float = 10.0
NAME: str = "Claire"
RAYS: tuple[float, ...] = (1.0, 0.8, 0.95, 0.85, 1.0, 0.75, 0.95, 0.8, 1.0, 0.8, 0.9, 0.85)
""" Relative length of each ray of the Claude logo, going around from the right. """


# Functions
def outline(box: QRectF) -> QPainterPath:
	""" Rounded box with a curved tail hooking out of its right side toward her. """
	shape = QPainterPath()
	shape.addRoundedRect(box, 16, 16)
	tail = QPainterPath()
	tail.moveTo(box.right() - 8, box.bottom() - 42)
	tail.quadTo(box.right() + 4, box.bottom() - 24, box.right() + 18, box.bottom() - 14)
	tail.quadTo(box.right() + 2, box.bottom() - 10, box.right() - 8, box.bottom() - 18)
	tail.closeSubpath()
	return shape.united(tail)


def paint_shadow(painter: QPainter, shape: QPainterPath) -> None:
	""" Soft warm shadow under the bubble, built from widening translucent strokes of its outline. """
	painter.setBrush(Qt.BrushStyle.NoBrush)
	for width in range(2, 20, 2):
		painter.setPen(QPen(QColor(90, 40, 20, 7), width, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
		painter.drawPath(shape.translated(0, 5))


def paint_paper(painter: QPainter, shape: QPainterPath, box: QRectF, now: float) -> None:
	""" Cream paper lit warmly from her name tag, with a sheen along its top edge and a rim of slowly turning colors. """
	fill = QLinearGradient(box.topLeft(), box.bottomLeft())
	fill.setColorAt(0, QColor(255, 253, 249))
	fill.setColorAt(1, QColor(250, 240, 230))
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(fill)
	painter.drawPath(shape)

	painter.save()
	painter.setClipPath(shape)
	light = QRadialGradient(box.topLeft() + QPointF(36, 0), 0.75 * box.width())
	light.setColorAt(0, QColor(255, 190, 140, 60))
	light.setColorAt(1, QColor(255, 190, 140, 0))
	painter.setBrush(light)
	painter.drawPath(shape)
	# Clipped to the shape, a 3 px stroke leaves a 1.5 px line on the inside of the edge
	sheen = QLinearGradient(box.topLeft(), box.topLeft() + QPointF(0, 22))
	sheen.setColorAt(0, QColor(255, 255, 255, 230))
	sheen.setColorAt(1, QColor(255, 255, 255, 0))
	painter.setPen(QPen(QBrush(sheen), 3))
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.drawPath(shape)
	painter.setPen(QPen(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 30), 7, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
	paint_logo(painter, box.bottomLeft() + QPointF(16, -4), 44, angle=0.15 * now)
	painter.restore()

	rim = QConicalGradient(box.center(), -45 * now % 360)
	for stop, color in ((0.0, ACCENT), (0.35, GOLD), (0.7, ROSE), (1.0, ACCENT)):
		rim.setColorAt(stop, color)
	painter.setPen(QPen(QBrush(rim), 1.6))
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.drawPath(shape)


def paint_twinkles(painter: QPainter, box: QRectF, now: float) -> None:
	""" Two glowing stars twinkling out of step astride the top right corner. """
	painter.save()
	painter.setPen(Qt.PenStyle.NoPen)
	opacity = painter.opacity()
	for offset, size, phase in ((QPointF(-6, -2), 9.0, 0.0), (QPointF(6, 10), 5.0, 2.1)):
		twinkle = 0.5 + 0.5 * math.sin(2.6 * now + phase)
		center = box.topRight() + offset
		radius = size * (0.75 + 0.25 * twinkle)
		painter.setOpacity(opacity * (0.45 + 0.55 * twinkle))
		glow = QRectF(center.x() - 2 * radius, center.y() - 2 * radius, 4 * radius, 4 * radius)
		painter.drawPixmap(glow, halo(GOLD.rgb()), QRectF(0, 0, 64, 64))
		painter.setBrush(GOLD)
		painter.drawPath(star(center, radius, angle=0.3 * now + phase))
		painter.setBrush(QColor(255, 255, 255))
		painter.drawEllipse(center, 0.22 * radius, 0.22 * radius)
	painter.restore()


def paint_tag(painter: QPainter, box: QRectF, now: float, name: str = NAME) -> None:
	""" Her name on a gradient pill straddling the top edge, behind the Claude logo, with a gleam sweeping across it now and then. """
	painter.setFont(QFont("Segoe UI", 8, QFont.Weight.Bold))
	tag = QRectF(box.left() + 14, box.top() - 10, painter.fontMetrics().horizontalAdvance(name) + 32, 20)
	pill = QPainterPath()
	pill.addRoundedRect(tag, 10, 10)
	fill = QLinearGradient(tag.topLeft(), tag.topRight())
	fill.setColorAt(0, ACCENT)
	fill.setColorAt(1, QColor(240, 150, 100))
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(fill)
	painter.drawPath(pill)

	sweep = (now % 3.5) / 0.9
	if sweep < 1:
		x = tag.left() - 24 + sweep * (tag.width() + 48)
		gleam = QLinearGradient(QPointF(x - 14, 0), QPointF(x + 14, 0))
		gleam.setColorAt(0, QColor(255, 255, 255, 0))
		gleam.setColorAt(0.5, QColor(255, 255, 255, 120))
		gleam.setColorAt(1, QColor(255, 255, 255, 0))
		painter.setBrush(gleam)
		painter.drawPath(pill)

	painter.setPen(QPen(QColor(255, 255, 255), 1.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
	paint_logo(painter, QPointF(tag.left() + 12, tag.center().y()), 5, angle=0)
	painter.drawText(tag.adjusted(16, 0, -4, 0), Qt.AlignmentFlag.AlignCenter, name)


def paint_button(painter: QPainter, center: QPointF, *, hide: bool) -> None:
	""" Round button straddling the bubble's top edge: a chevron down to hide her, a cross to drop what she is listening to. """
	painter.setPen(QPen(ACCENT, 1.2))
	painter.setBrush(QColor(255, 250, 238))
	painter.drawEllipse(center, BUTTON_RADIUS, BUTTON_RADIUS)
	reach = 0.45 * BUTTON_RADIUS
	painter.setPen(QPen(INK, 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
	if hide:
		half = 0.5 * reach
		painter.drawPolyline([center + QPointF(-reach, -half), center + QPointF(0, half), center + QPointF(reach, -half)])
		return
	painter.drawLine(center + QPointF(-reach, -reach), center + QPointF(reach, reach))
	painter.drawLine(center + QPointF(-reach, reach), center + QPointF(reach, -reach))


def paint_logo(painter: QPainter, center: QPointF, radius: float, angle: float) -> None:
	""" The Claude logo in the painter's pen, its rays turned by `angle` radians, stroked as one path so overlaps never darken. """
	logo = QPainterPath()
	for i, length in enumerate(RAYS):
		theta = angle + i * math.tau / len(RAYS)
		logo.moveTo(center)
		logo.lineTo(center + QPointF(math.cos(theta), -math.sin(theta)) * radius * length)
	painter.drawPath(logo)


def paint_next_mark(painter: QPainter, box: QRectF, now: float) -> None:
	""" Little chevron bobbing in the bottom right corner once the whole text is typed. """
	bob = 2.0 * math.sin(5 * now)
	corner = QPointF(box.right() - PADDING, box.bottom() - 8 + bob)
	mark = QPainterPath()
	mark.moveTo(corner + QPointF(-5, -3))
	mark.lineTo(corner + QPointF(0, 2))
	mark.lineTo(corner + QPointF(5, -3))
	painter.setPen(QPen(ACCENT, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.drawPath(mark)


def on_whole_pixels(painter: QPainter, point: QPointF) -> QPointF:
	""" The painter's `point`, moved to the nearest whole pixel of the screen, where Qt draws text sharp. """
	to_screen = painter.deviceTransform()
	on_screen = to_screen.map(point)
	inverse, _ = to_screen.inverted()
	return inverse.map(QPointF(round(on_screen.x()), round(on_screen.y())))

