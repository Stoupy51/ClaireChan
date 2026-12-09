""" How a menu paints its rows' values, its sliders, switches and open lists. """
# Imports
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QLinearGradient, QPainter, QPen

from clairechan.face.bubble.paper import GOLD
from clairechan.face.effects import ACCENT
from clairechan.face.markdown import INK
from clairechan.face.menu.rows import Checklist, Choice, Listed

# Constants
OPTION: float = 26.0
""" Height of an option in the list of an open `Choice`. """
OPTIONS_WIDTH: float = 160.0
MAX_OPTIONS: int = 6
""" Options an open list shows at once, the mouse wheel scrolling through the others. """
SHOWN_WIDTH: float = 100.0
""" Widest the value at the right end of a row gets, cut with an ellipsis beyond, so that it never covers the label. """
ICONS: str = "Segoe MDL2 Assets"
MUTED: QColor = QColor(INK.red(), INK.green(), INK.blue(), 150)
TRACK_LEFT: float = 132.0
""" Where the slider's track starts, from the left of its row, past its icon and label. """
CHECKED: str = "\ue73e"


# Functions
def paint_value(painter: QPainter, value: str, row: QRectF, chevron: str, *, hovered: bool) -> None:
	""" `value` at the right end of a row, cut to `SHOWN_WIDTH`, before a `chevron` that tells a click shows more. """
	painter.setPen(ACCENT if hovered else MUTED)
	painter.setFont(QFont("Segoe UI", 9))
	right = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
	value = painter.fontMetrics().elidedText(value, Qt.TextElideMode.ElideRight, round(SHOWN_WIDTH))
	painter.drawText(row.adjusted(0, 0, -26, 0), right, value)
	painter.setFont(QFont(ICONS, 8))
	painter.drawText(row.adjusted(0, 0, -8, 0), right, chevron)


def option_rects(row: QRectF, count: int, page: QRectF | None = None, first: int = 0) -> list[QRectF]:
	""" Where the options of a `Choice` or a `Checklist` are listed when it opens, at most `MAX_OPTIONS` from the one at `first`:
	under the right end of its row, or above it when the bottom of the `page` they are drawn on leaves no room under it.

	>>> [box.top() for box in option_rects(QRectF(0, 100, 200, 34), 3)]
	[134.0, 160.0, 186.0]
	>>> [box.top() for box in option_rects(QRectF(0, 150, 200, 34), 9, QRectF(0, 0, 200, 220), first=5)]
	[46.0, 72.0, 98.0, 124.0]
	"""
	shown = min(count - first, MAX_OPTIONS)
	top = row.bottom()
	if page is not None and top + shown * OPTION > page.bottom() and row.top() - shown * OPTION >= page.top():
		top = row.top() - shown * OPTION
	width = min(row.width() - 38, max(OPTIONS_WIDTH, row.width() * 0.75))
	return [QRectF(row.right() - width, top + index * OPTION, width, OPTION) for index in range(shown)]


def paint_options(painter: QPainter, listed: Listed, row: QRectF, page: QRectF, first: int, pointer: QPointF) -> None:
	""" The options of an open `listed` from `first`, over the rows around it.
	Those picked are in the accent, a checked one with a check mark, and the one under `pointer` is tinted. """
	boxes = option_rects(row, len(listed.options), page, first)
	whole = boxes[0].united(boxes[-1])
	painter.setPen(QPen(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 90), 1))
	painter.setBrush(QColor(255, 253, 249))
	painter.drawRoundedRect(whole, 8, 8)
	if pointed := next((box for box in boxes if box.contains(pointer)), None):
		paint_hover(painter, pointed.adjusted(3, 2, -3, -2))

	picked = {listed.index} if isinstance(listed, Choice) else listed.chosen
	for index, box in enumerate(boxes, start=first):
		painter.setPen(ACCENT if index in picked else INK)
		painter.setFont(QFont("Segoe UI", 9))
		text = painter.fontMetrics().elidedText(listed.options[index], Qt.TextElideMode.ElideRight, round(box.width() - 34))
		painter.drawText(box.adjusted(10, 0, -24, 0), Qt.AlignmentFlag.AlignVCenter, text)
		if isinstance(listed, Checklist) and index in picked:
			painter.setFont(QFont(ICONS, 8))
			painter.drawText(box.adjusted(0, 0, -10, 0), Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight, CHECKED)

	if len(listed.options) > len(boxes):
		paint_scroll_bar(painter, whole, first / len(listed.options), len(boxes) / len(listed.options))


def paint_scroll_bar(painter: QPainter, list_box: QRectF, start: float, share: float) -> None:
	""" A thin bar at the right of a list longer than it shows, from `start` down a `share` of its height. """
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 110))
	height = list_box.height()
	painter.drawRoundedRect(QRectF(list_box.right() - 4, list_box.top() + start * height, 2, share * height), 1, 1)


def paint_hover(painter: QPainter, rect: QRectF) -> None:
	tint = QLinearGradient(rect.topLeft(), rect.topRight())
	tint.setColorAt(0, QColor(ACCENT.red(), ACCENT.green(), ACCENT.blue(), 46))
	tint.setColorAt(1, QColor(GOLD.red(), GOLD.green(), GOLD.blue(), 30))
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(tint)
	painter.drawRoundedRect(rect, 10, 10)


def slider_track(row: QRectF) -> QRectF:
	return QRectF(row.left() + TRACK_LEFT, row.center().y() - 2, row.width() - TRACK_LEFT - 46, 4)


def paint_slider(painter: QPainter, track: QRectF, value: float) -> None:
	""" A rounded track filled from its left up to `value`, from 0 to 1, with a knob there. """
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(INK.red(), INK.green(), INK.blue(), 34))
	painter.drawRoundedRect(track, 2, 2)
	filled = QLinearGradient(track.topLeft(), track.topRight())
	filled.setColorAt(0, ACCENT)
	filled.setColorAt(1, GOLD)
	painter.setBrush(filled)
	painter.drawRoundedRect(QRectF(track.left(), track.top(), track.width() * value, track.height()), 2, 2)
	knob = QPointF(track.left() + track.width() * value, track.center().y())
	painter.setPen(QPen(ACCENT, 1.6))
	painter.setBrush(QColor(255, 253, 249))
	painter.drawEllipse(knob, 7, 7)


def paint_switch(painter: QPainter, track: QRectF, on: float) -> None:
	""" A pill whose knob sits on its right and fills it with the accent at `on` 1, on its left at 0. """
	radius = track.height() / 2
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(INK.red(), INK.green(), INK.blue(), 46))
	painter.drawRoundedRect(track, radius, radius)
	painter.save()
	painter.setOpacity(painter.opacity() * on)
	painter.setBrush(ACCENT)
	painter.drawRoundedRect(track, radius, radius)
	painter.restore()
	knob = QPointF(track.left() + radius + (track.width() - 2 * radius) * on, track.center().y())
	painter.setBrush(QColor(255, 253, 249))
	painter.drawEllipse(knob, radius - 3, radius - 3)

