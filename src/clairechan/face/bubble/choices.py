""" The buttons of her bubble, which answer it with a click as her voice does with a word. """
# Imports
from collections.abc import Sequence
from dataclasses import dataclass
from itertools import accumulate

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

from clairechan.face.markdown import INK

# Constants
HEIGHT: float = 30.0
GAP: float = 8.0
ROW: float = HEIGHT + 12.0
""" What the buttons add under the text of a bubble, their space above included. """
YES: QColor = QColor(47, 179, 106)
EDGE: QColor = QColor(217, 211, 202)


# Classes
@dataclass(frozen=True)
class Permit:
	""" The user's answer to the permission request her bubble asks, or to a question the options they picked, once allowed. """
	request: int
	allowed: bool


@dataclass(frozen=True)
class Option:
	""" A choice of the question of Claude's her bubble asks, by its place from 0: Other comes after the last option. """
	request: int
	place: int


@dataclass(frozen=True)
class Keeping:
	""" The user's word on the proposals of the dream her bubble shows, by their numbers. """
	numbers: tuple[int, ...]
	kept: bool


type Picked = Permit | Option | Keeping


@dataclass(frozen=True)
class Choice:
	label: str
	picked: Picked
	filled: bool = False
	""" Whether its button stands out in green, as the yes does. """


# Functions
def font() -> QFont:
	return QFont("Segoe UI", 10, QFont.Weight.DemiBold)


def widths(choices: Sequence[Choice]) -> list[float]:
	metrics = QFontMetricsF(font())
	return [metrics.horizontalAdvance(choice.label) + 40 for choice in choices]


def row_width(choices: Sequence[Choice]) -> float:
	return sum(widths(choices)) + GAP * max(0, len(choices) - 1)


def boxes(choices: Sequence[Choice], left: float, top: float) -> list[QRectF]:
	""" Where each button goes, side by side from `left`. """
	sizes = widths(choices)
	lefts = accumulate((width + GAP for width in sizes), initial=left)
	return [QRectF(x, top, width, HEIGHT) for x, width in zip(lefts, sizes, strict=False)]


def paint(painter: QPainter, choices: Sequence[Choice], places: Sequence[QRectF]) -> None:
	painter.setFont(font())
	for choice, box in zip(choices, places, strict=True):
		painter.setPen(QPen(YES if choice.filled else EDGE, 1.6))
		painter.setBrush(YES if choice.filled else QColor(255, 255, 255))
		painter.drawRoundedRect(box, HEIGHT / 2, HEIGHT / 2)
		painter.setPen(QColor(255, 255, 255) if choice.filled else INK)
		painter.drawText(box, Qt.AlignmentFlag.AlignCenter, choice.label)


def under(point: QPointF, choices: Sequence[Choice], places: Sequence[QRectF]) -> Picked | None:
	""" What the button under `point` picks, None when none is there. """
	return next((choice.picked for choice, box in zip(choices, places, strict=True) if box.contains(point)), None)

