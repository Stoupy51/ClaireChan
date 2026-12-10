""" What the demo video draws over the desktop: the chapters' headlines, what the user says, the title cards and the pointer. """
# Imports
import math

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QLinearGradient, QPainter, QPainterPath, QPen, QPixmap, QRadialGradient

from clairechan.face.effects import ACCENT
from clairechan.modules import skins

# Constants
UI: str = "Segoe UI"
WHITE: QColor = QColor(255, 255, 255)
MUTED: QColor = QColor(255, 255, 255, 170)
PEACH: QColor = QColor(240, 160, 130)
LEAVE_S: float = 0.3
""" How long a headline takes to leave once the next one comes. """
BIG_S: float = 3.4
""" How long a headline stays in full before folding into its tag. """
FOLD_S: float = 0.4


# Functions
def font(size: float, weight: QFont.Weight = QFont.Weight.Normal, family: str = UI) -> QFont:
	shown = QFont(family)
	shown.setPixelSize(round(size))
	shown.setWeight(weight)
	return shown


def headline(painter: QPainter, numbers: tuple[int, int], title: str, subtitle: str, age: float) -> None:
	""" The chapter's number, title and subtitle on the left of the frame for `BIG_S`, then folded into a tag at its top left.

	Args:
		numbers: The chapter's and how many there are.
		age:     Seconds since it came, or since it started to leave when negative, from `-LEAVE_S` to 0.
	"""
	if age < 0 or age > BIG_S:
		folded = 1.0 if age < 0 else ease((age - BIG_S) / FOLD_S)
		painter.save()
		painter.setOpacity(folded * (ease(1 + age / LEAVE_S) if age < 0 else 1.0))
		tag(painter, numbers[0], title.replace("\n", " "))
		painter.restore()
	if 0 <= age < BIG_S + FOLD_S:
		painter.save()
		leaving = 1 - ease((age - BIG_S) / FOLD_S)
		painter.translate(0, -40 * (1 - leaving))
		big(painter, numbers, title, subtitle, age, leaving)
		painter.restore()


def big(painter: QPainter, numbers: tuple[int, int], title: str, subtitle: str, age: float, leaving: float) -> None:
	""" The headline in full, each line sliding in after the one above, over a shade that keeps it readable. """
	shade = QLinearGradient(0, 0, 1150, 0)
	shade.setColorAt(0, QColor(8, 6, 14, round(235 * leaving * min(1.0, age / 0.25))))
	shade.setColorAt(0.6, QColor(8, 6, 14, round(170 * leaving * min(1.0, age / 0.25))))
	shade.setColorAt(1, QColor(8, 6, 14, 0))
	painter.fillRect(QRectF(0, 0, 1150, 1080), shade)

	def line(delay: float, y: float, text: str, shown: QFont, color: QColor) -> None:
		progress = ease((age - delay) / 0.45)
		painter.setOpacity(leaving * min(1.0, max(0.0, (age - delay) / 0.2)))
		painter.setFont(shown)
		painter.setPen(color)
		painter.drawText(QPointF(96 - 80 * (1 - progress), y), text)

	number, total = numbers
	line(0.0, 150, f"{number:02d}", font(28, QFont.Weight.Bold), PEACH)
	line(0.0, 150, f"{' ' * 6}/  {total:02d}", font(28), MUTED)
	titles = title.split("\n")
	for row, text in enumerate(titles):
		line(0.06 + 0.07 * row, 240 + 84 * row, text, font(72, QFont.Weight.Bold), WHITE)
	bottom = 240 + 84 * (len(titles) - 1) + 40
	painter.setOpacity(leaving)
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(ACCENT)
	painter.drawRoundedRect(QRectF(98, bottom, 150 * (1.0 if age < 0 else ease((age - 0.2) / 0.4)), 6), 3, 3)
	for row, text in enumerate(subtitle.split("\n")):
		line(0.3 + 0.06 * row, bottom + 62 + 40 * row, text, font(28), MUTED)
	painter.restore()


def tag(painter: QPainter, number: int, title: str) -> None:
	""" The chapter's number and title on a dark pill at the top left. """
	words = font(24, QFont.Weight.Bold)
	card = QRectF(40, 34, QFontMetricsF(words).horizontalAdvance(title) + 104, 52)
	shadow(painter, card, 26)
	painter.setPen(QPen(QColor(255, 255, 255, 26), 1))
	painter.setBrush(QColor(16, 16, 24, 225))
	painter.drawRoundedRect(card, 26, 26)
	painter.setFont(font(20, QFont.Weight.Bold))
	painter.setPen(PEACH)
	painter.drawText(QPointF(card.left() + 24, card.top() + 34), f"{number:02d}")
	painter.setFont(words)
	painter.setPen(WHITE)
	painter.drawText(QPointF(card.left() + 72, card.top() + 35), title)


def caption(painter: QPainter, who: str, badges: tuple[str, ...], text: str, said: float, level: float) -> None:
	""" What the user says, on a dark card at the bottom left.

	It shows who speaks, badges such as the language Whisper hears, and the words said so far.

	Args:
		said:  Share of the text said so far, from 0 to 1, shown a whole word at a time.
		level: Loudness of the voice for the microphone's rings, from 0 for silence to 1.
	"""
	words = font(30, QFont.Weight.DemiBold)
	width = max(420.0, QFontMetricsF(words).horizontalAdvance(text) + 150)
	card = QRectF(72, 820, width, 112)
	shadow(painter, card, 22)
	painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
	painter.setBrush(QColor(16, 16, 24, 230))
	painter.drawRoundedRect(card, 22, 22)

	mic = QPointF(card.left() + 56, card.center().y())
	painter.setPen(Qt.PenStyle.NoPen)
	for ring in range(3):
		painter.setBrush(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), round(70 * level / (ring + 1))))
		painter.drawEllipse(mic, 26 + 7 * ring * level, 26 + 7 * ring * level)
	painter.setBrush(ACCENT)
	painter.drawEllipse(mic, 24, 24)
	painter.setPen(QPen(WHITE, 2.4, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
	painter.setBrush(WHITE)
	painter.drawRoundedRect(QRectF(mic.x() - 5, mic.y() - 13, 10, 17), 5, 5)
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.drawArc(QRectF(mic.x() - 9, mic.y() - 8, 18, 16), 200 * 16, 140 * 16)
	painter.drawLine(mic + QPointF(0, 8), mic + QPointF(0, 12))

	left = card.left() + 104
	label = font(15, QFont.Weight.Bold)
	painter.setFont(label)
	painter.setPen(PEACH)
	painter.drawText(QPointF(left, card.top() + 36), who.upper())
	x = left + QFontMetricsF(label).horizontalAdvance(who.upper()) + 12
	painter.setFont(font(12, QFont.Weight.Bold))
	for badge in badges:
		box = QRectF(x, card.top() + 19, QFontMetricsF(font(12, QFont.Weight.Bold)).horizontalAdvance(badge) + 18, 22)
		painter.setPen(QPen(QColor(240, 160, 130, 160), 1.2))
		painter.drawRoundedRect(box, 6, 6)
		painter.drawText(box, Qt.AlignmentFlag.AlignCenter, badge)
		x = box.right() + 8
	units, glue = (text.split(" "), " ") if " " in text else (list(text), "")
	painter.setFont(words)
	painter.setPen(WHITE)
	painter.drawText(QPointF(left, card.top() + 82), glue.join(units[:math.ceil(len(units) * said)]))


def title_card(painter: QPainter, sprite: str, lines: tuple[str, ...], footer: tuple[str, ...], appeared: float) -> None:
	""" A full-screen card: her sprite on a glow, her name, lines under it, and footer lines, each sliding in after the one above as
	`appeared` goes to 1 and beyond. """
	painter.fillRect(QRectF(0, 0, 1920, 1080), QColor(12, 10, 20, 235))
	glow = QRadialGradient(QPointF(1390, 560), 560)
	glow.setColorAt(0, QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 95))
	glow.setColorAt(1, QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 0))
	painter.fillRect(QRectF(0, 0, 1920, 1080), glow)

	rise = 60 * (1 - ease(appeared))
	pixmap = QPixmap(str(skins.current().path / f"{sprite}.png"))
	height = 760.0
	width = height * pixmap.width() / pixmap.height()
	painter.drawPixmap(QRectF(1390 - width / 2, 1080 - height + rise, width, height), pixmap, QRectF(pixmap.rect()))

	name = QPainterPath()
	name.addText(QPointF(150, 430 + rise / 2), font(132, QFont.Weight.Bold), "Claire")
	shine = QLinearGradient(150, 320, 900, 430)
	shine.setColorAt(0, QColor(255, 214, 186))
	shine.setColorAt(1, ACCENT)
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(shine)
	painter.drawPath(name)
	shown = [(font(40, QFont.Weight.DemiBold), WHITE, line) for line in lines[:1]] + [(font(30), MUTED, line) for line in lines[1:]]
	shown += [(font(26, family="Cascadia Mono") if line.startswith(("uv ", "git ")) else font(24), MUTED, line) for line in footer]
	faded = painter.opacity()
	for row, (face, color, line) in enumerate(shown):
		progress = ease((appeared - 0.35 - 0.35 * row) * 1.4)
		painter.setOpacity(faded * min(1.0, max(0.0, (appeared - 0.35 - 0.35 * row) * 2.5)))
		painter.setFont(face)
		painter.setPen(color)
		painter.drawText(QPointF(156 - 50 * (1 - progress), 520 + 58 * row + (40 if row > len(lines) - 1 else 0)), line)


def shadow(painter: QPainter, card: QRectF, radius: float) -> None:
	painter.setPen(Qt.PenStyle.NoPen)
	for spread in range(1, 12):
		painter.setBrush(QColor(0, 0, 0, 9))
		painter.drawRoundedRect(card.adjusted(-spread, -spread + 4, spread, spread + 8), radius + spread, radius + spread)


def pointer(painter: QPainter, tip: QPointF, held: float | None) -> None:
	""" The mouse pointer, with a ring around its tip while its button is down that closes as a long press lets her be dragged.

	Args:
		held: Share of the long press done, from 0 to 1, or None while the button is up.
	"""
	if held is not None:
		ring = QRectF(tip.x() - 15, tip.y() - 15, 30, 30)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 70))
		painter.drawEllipse(ring)
		painter.setPen(QPen(ACCENT, 3, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
		painter.setBrush(Qt.BrushStyle.NoBrush)
		painter.drawArc(ring, 90 * 16, round(-360 * 16 * held))
	arrow = QPainterPath(tip)
	for x, y in ((0, 25), (6, 19.5), (10, 28.5), (14, 26.8), (10, 18), (18, 18)):
		arrow.lineTo(tip + QPointF(x, y))
	arrow.closeSubpath()
	painter.setPen(QPen(QColor(10, 10, 14), 1.6, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
	painter.setBrush(WHITE)
	painter.drawPath(arrow)


def ease(progress: float) -> float:
	""" Cubic ease-out of a progress clamped to 0 to 1, the curve of her slides.

	>>> ease(0.0), ease(1.0), ease(2.0)
	(0.0, 1.0, 1.0)
	"""
	return 1 - (1 - min(1.0, max(0.0, progress))) ** 3


def level(now: float) -> float:
	""" A voice's loudness at `now`, from 0.35 to 1, wavering like speech. """
	return 0.35 + 0.65 * abs(math.sin(9.1 * now) * math.sin(3.7 * now + 1.3))

