""" The desktop the demo video happens on: an editor on the code she fixes, a chat window to dictate into, and the taskbar. """
# Imports
import re
from collections.abc import Callable
from dataclasses import dataclass
from functools import partial

from cards import MUTED, WHITE, font
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import (
	QColor,
	QConicalGradient,
	QFont,
	QFontMetricsF,
	QImage,
	QLinearGradient,
	QPainter,
	QPainterPath,
	QPen,
	QPicture,
	QRadialGradient,
)

from clairechan.face.avatar import face

# Constants
WIDTH: int = 1920
HEIGHT: int = 1080
TASKBAR: float = 48.0
MONO: str = "Cascadia Mono"
RIGHT: Qt.AlignmentFlag = Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignRight
CODE: QColor = QColor(212, 212, 212)
SYNTAX: dict[str, QColor] = {
	"comment": QColor(106, 153, 85), "string": QColor(206, 145, 120), "keyword": QColor(197, 134, 192),
	"number": QColor(181, 206, 168), "call": QColor(220, 220, 170),
}
""" The colors of VS Code's dark theme, by group of `TOKENS`. """
TOKENS: re.Pattern[str] = re.compile(
	r'(?P<comment>#.*)|(?P<string>[rf]*"[^"]*"?)|(?P<keyword>\b(?:def|return|class|import|from|lambda|if|else|for|in|not|and|or|None|True|False)\b)'
	r"|(?P<number>\b\d+\b)|(?P<call>\w+(?=\())",
)
EXPORT: tuple[str, ...] = (
	'""" Exports a document to the formats a user downloads. """',
	"from pathlib import Path",
	"",
	"from app.documents import Document",
	"",
	"",
	"def export_pdf(document: Document, folder: Path) -> Path:",
	'\t""" Writes the document as a PDF named after its title. """',
	"\tname = document.title.strip()",
	'\tpath = folder / f"{name}.pdf"',
	"\tpath.write_bytes(document.render_pdf())",
	"\treturn path",
	"",
	"",
	"def export_csv(document: Document, folder: Path) -> Path:",
	'\tpath = folder / f"{document.slug}.csv"',
	"\tpath.write_text(document.table().to_csv())",
	"\treturn path",
)
""" The file the editor shows, whose `BROKEN` line crashes on a document without a title. """
BROKEN: int = 8
FIX: str = '\tname = (document.title or "Untitled").strip()'
FILES: tuple[tuple[int, str], ...] = (
	(0, "src/app"), (1, "__init__.py"), (1, "documents.py"), (1, "export.py"), (1, "views.py"),
	(0, "tests"), (1, "test_export.py"), (0, "pyproject.toml"), (0, "README.md"),
)
""" The editor's file tree, each name with its depth. """
EDITOR_FRAME: QRectF = QRectF(64, 44, 1150, 800)
CODE_TOP: float = EDITOR_FRAME.top() + 34 + 66
CODE_LEFT: float = EDITOR_FRAME.left() + 48 + 230
CHAT_FRAME: QRectF = QRectF(1250, 70, 600, 470)
CHAT_FIELD: QRectF = QRectF(CHAT_FRAME.left() + 18, CHAT_FRAME.bottom() - 70, CHAT_FRAME.width() - 36, 52)
""" The chat window's message field, where the dictation types. """
TRAY_ICON: QRectF = QRectF(WIDTH - 162, HEIGHT - TASKBAR / 2 - 11, 22, 22)
""" Her face by the clock, which opens her menu. """


# Classes
@dataclass(frozen=True)
class Desktop:
	""" The desktop in layers, as vectors to stay sharp when zoomed: the editor before and after her fix, the chat, the taskbar. """
	broken: QPicture
	fixed: QPicture
	chat: QPicture
	taskbar: QPicture


# Functions
def wallpaper(scale: float) -> QImage:
	""" A dark gradient lit by soft colored glows, `scale` times the video's size so the camera can zoom in on it. """
	image = QImage(round(WIDTH * scale), round(HEIGHT * scale), QImage.Format.Format_RGB32)
	painter = QPainter(image)
	painter.scale(scale, scale)
	sky = QLinearGradient(0, 0, WIDTH, HEIGHT)
	sky.setColorAt(0, QColor(20, 22, 44))
	sky.setColorAt(1, QColor(52, 28, 58))
	painter.fillRect(QRectF(0, 0, WIDTH, HEIGHT), sky)
	glows = (
		(QPointF(0.2, 0.2), 0.5, QColor(217, 119, 87, 80)), (QPointF(0.88, 0.12), 0.38, QColor(120, 90, 210, 70)),
		(QPointF(0.72, 0.95), 0.5, QColor(236, 138, 150, 60)), (QPointF(0.04, 0.92), 0.32, QColor(70, 120, 220, 55)),
	)
	for center, radius, color in glows:
		light = QRadialGradient(QPointF(center.x() * WIDTH, center.y() * HEIGHT), radius * WIDTH)
		light.setColorAt(0, color)
		light.setColorAt(1, QColor(color.red(), color.green(), color.blue(), 0))
		painter.fillRect(QRectF(0, 0, WIDTH, HEIGHT), light)
	painter.end()
	return image


def desktop() -> Desktop:
	fixed = (*EXPORT[:BROKEN], FIX, *EXPORT[BROKEN + 1:])
	return Desktop(
		picture(partial(editor, lines=EXPORT)), picture(partial(editor, lines=fixed)), picture(chat), picture(taskbar),
	)


def picture(draw: Callable[[QPainter], None]) -> QPicture:
	drawn = QPicture()
	painter = QPainter(drawn)
	painter.setRenderHint(QPainter.RenderHint.Antialiasing)
	draw(painter)
	painter.end()
	return drawn


def window(painter: QPainter, frame: QRectF, title: str, body: QColor) -> QRectF:
	""" A window with its shadow, title bar and buttons, returning the area under its title bar. """
	painter.setPen(Qt.PenStyle.NoPen)
	for spread in range(1, 16):
		painter.setBrush(QColor(0, 0, 0, 7))
		painter.drawRoundedRect(frame.adjusted(-spread, -spread + 6, spread, spread + 10), 10 + spread, 10 + spread)
	painter.setBrush(body)
	painter.drawRoundedRect(frame, 9, 9)
	bar = QRectF(frame.left(), frame.top(), frame.width(), 34)
	painter.setBrush(QColor(38, 39, 48))
	top = QPainterPath()
	top.addRoundedRect(bar.adjusted(0, 0, 0, 9), 9, 9)
	painter.save()
	painter.setClipRect(bar)
	painter.drawPath(top)
	painter.restore()
	painter.setFont(font(13))
	painter.setPen(QColor(200, 200, 210))
	painter.drawText(bar, Qt.AlignmentFlag.AlignCenter, title)
	painter.setPen(QPen(QColor(190, 190, 200), 1.2))
	right = bar.right() - 24
	painter.drawLine(QPointF(right - 6, bar.center().y() - 6), QPointF(right + 6, bar.center().y() + 6))
	painter.drawLine(QPointF(right - 6, bar.center().y() + 6), QPointF(right + 6, bar.center().y() - 6))
	painter.drawRect(QRectF(right - 52, bar.center().y() - 6, 12, 12))
	painter.drawLine(QPointF(right - 100, bar.center().y()), QPointF(right - 88, bar.center().y()))
	painter.setPen(QPen(QColor(255, 255, 255, 22), 1))
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.drawRoundedRect(frame, 9, 9)
	return QRectF(frame.left(), bar.bottom(), frame.width(), frame.height() - bar.height())


def editor(painter: QPainter, lines: tuple[str, ...]) -> None:
	area = window(painter, EDITOR_FRAME, "export.py - app - Visual Studio Code", QColor(30, 31, 38))
	status = QRectF(area.left(), area.bottom() - 24, area.width(), 24)
	painter.fillRect(QRectF(area.left(), area.top(), 48, area.height() - 24), QColor(36, 37, 46))
	for row in range(4):
		painter.setPen(QPen(QColor(150, 150, 165) if row else WHITE, 1.6))
		painter.drawRoundedRect(QRectF(area.left() + 14, area.top() + 16 + 48 * row, 20, 20), 4, 4)
	painter.fillRect(QRectF(area.left(), area.top() + 10, 2, 32), WHITE)

	sidebar = QRectF(area.left() + 48, area.top(), 230, area.height() - 24)
	painter.fillRect(sidebar, QColor(26, 27, 33))
	painter.setFont(font(12, QFont.Weight.Bold))
	painter.setPen(QColor(170, 170, 185))
	painter.drawText(QPointF(sidebar.left() + 18, sidebar.top() + 26), "EXPLORER")
	painter.drawText(QPointF(sidebar.left() + 18, sidebar.top() + 56), "APP")
	painter.setFont(font(14))
	for row, (depth, name) in enumerate(FILES):
		y = sidebar.top() + 70 + 26 * row
		x = sidebar.left() + 24 + 20 * depth
		if name == "export.py":
			painter.fillRect(QRectF(sidebar.left(), y, sidebar.width(), 26), QColor(55, 58, 75))
		painter.setPen(QColor(220, 220, 230) if "." in name else QColor(170, 170, 185))
		painter.drawText(QPointF(x, y + 18), name)
		if name.endswith(".py"):
			painter.fillRect(QRectF(x - 14, y + 9, 8, 8), QColor(80, 140, 220))

	tabs = QRectF(sidebar.right(), area.top(), area.right() - sidebar.right(), 36)
	painter.fillRect(tabs, QColor(24, 25, 31))
	for column, name in enumerate(("export.py", "test_export.py")):
		tab = QRectF(tabs.left() + 150 * column, tabs.top(), 150, 36)
		if not column:
			painter.fillRect(tab, QColor(30, 31, 38))
			painter.fillRect(QRectF(tab.left(), tab.top(), tab.width(), 2), QColor(0, 122, 204))
		painter.setFont(font(14))
		painter.setPen(WHITE if not column else QColor(150, 150, 165))
		painter.drawText(tab, Qt.AlignmentFlag.AlignCenter, name)
	painter.setFont(font(13))
	painter.setPen(QColor(150, 150, 165))
	painter.drawText(QPointF(tabs.left() + 16, tabs.bottom() + 20), "src  >  app  >  export.py")
	code(painter, lines, QRectF(tabs.left(), CODE_TOP, tabs.width(), status.top() - CODE_TOP))

	painter.fillRect(status, QColor(0, 122, 204))
	painter.setFont(font(13))
	painter.setPen(WHITE)
	painter.drawText(status.adjusted(12, 0, -12, 0), Qt.AlignmentFlag.AlignVCenter, "main")
	painter.drawText(status.adjusted(12, 0, -16, 0), RIGHT, "Python 3.14    UTF-8    LF")


def code(painter: QPainter, lines: tuple[str, ...], area: QRectF) -> None:
	""" The lines numbered and colored as VS Code shows them, the one she changes marked in the gutter once changed. """
	mono = font(16, family=MONO)
	advance = QFontMetricsF(mono).horizontalAdvance
	painter.save()
	painter.setClipRect(area)
	painter.setFont(mono)
	for row, line in enumerate(lines):
		y = area.top() + 24 * row
		if line == FIX:
			painter.fillRect(QRectF(area.left(), y, area.width(), 24), QColor(46, 160, 67, 46))
			painter.fillRect(QRectF(area.left() + 52, y, 4, 24), QColor(46, 160, 67))
		painter.setPen(QColor(110, 112, 128))
		painter.drawText(QRectF(area.left(), y, 44, 24), RIGHT, str(row + 1))
		text = line.replace("\t", "    ")
		x, end = area.left() + 72, 0
		for token in TOKENS.finditer(text):
			for part, color in ((text[end:token.start()], CODE), (token.group(), SYNTAX[token.lastgroup or "call"])):
				painter.setPen(color)
				painter.drawText(QPointF(x, y + 18), part)
				x += advance(part)
			end = token.end()
		painter.setPen(CODE)
		painter.drawText(QPointF(x, y + 18), text[end:])
	painter.restore()


def chat(painter: QPainter) -> None:
	""" A team's chat, two messages in, its field empty for the dictation. """
	area = window(painter, CHAT_FRAME, "Team chat", QColor(32, 33, 40))
	messages = (("Léa", QColor(88, 101, 242), "Standup in 5 min, everyone ready?"), ("Hugo", QColor(46, 160, 67), "On my way!"))
	for row, (name, color, text) in enumerate(messages):
		top = area.top() + 26 + 84 * row
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(color)
		painter.drawEllipse(QRectF(area.left() + 22, top, 40, 40))
		painter.setFont(font(16, QFont.Weight.Bold))
		painter.setPen(WHITE)
		painter.drawText(QPointF(area.left() + 78, top + 16), name)
		painter.setFont(font(17))
		painter.setPen(QColor(220, 220, 228))
		painter.drawText(QPointF(area.left() + 78, top + 42), text)
	painter.setPen(QPen(QColor(255, 255, 255, 30), 1))
	painter.setBrush(QColor(44, 45, 54))
	painter.drawRoundedRect(CHAT_FIELD, 10, 10)


def chat_text(painter: QPainter, text: str, *, caret: bool) -> None:
	""" What the dictation typed so far into the chat's field, or its placeholder before. """
	painter.setFont(font(18))
	painter.setPen(WHITE if text else MUTED)
	field = CHAT_FIELD.adjusted(18, 0, -18, 0)
	painter.drawText(field, Qt.AlignmentFlag.AlignVCenter, text or "Message #team")
	if caret:
		x = field.left() + (QFontMetricsF(font(18)).horizontalAdvance(text) if text else 0) + 2
		painter.fillRect(QRectF(x, field.center().y() - 12, 2, 24), WHITE)


def taskbar(painter: QPainter) -> None:
	""" Windows 11's taskbar: centered app icons, the editor and the chat open, and her tray icon by the clock. """
	bar = QRectF(0, HEIGHT - TASKBAR, WIDTH, TASKBAR)
	painter.fillRect(bar, QColor(28, 28, 36, 245))
	painter.fillRect(QRectF(0, bar.top(), WIDTH, 1), QColor(255, 255, 255, 24))
	icons = (start_icon, search_icon, folder_icon, editor_icon, chat_icon, browser_icon)
	for i, icon in enumerate(icons):
		center = QPointF(WIDTH / 2 + 48 * (i - (len(icons) - 1) / 2), bar.center().y())
		icon(painter, center)
		if icon in (editor_icon, chat_icon):
			painter.setPen(Qt.PenStyle.NoPen)
			painter.setBrush(QColor(200, 200, 210))
			painter.drawRoundedRect(QRectF(center.x() - 4, bar.bottom() - 5, 8, 3), 1.5, 1.5)

	painter.setPen(QPen(QColor(220, 220, 230), 1.4))
	arrow, middle = TRAY_ICON.left() - 18, bar.center().y()
	painter.drawPolyline([QPointF(arrow - 5, middle + 3), QPointF(arrow, middle - 2), QPointF(arrow + 5, middle + 3)])
	disc = QPainterPath()
	disc.addEllipse(TRAY_ICON)
	painter.save()
	painter.setClipPath(disc)
	painter.drawPixmap(TRAY_ICON, face(64), QRectF(0, 0, 64, 64))
	painter.restore()
	painter.setFont(font(13))
	painter.setPen(WHITE)
	clock = QRectF(WIDTH - 110, bar.top(), 96, TASKBAR)
	painter.drawText(clock.adjusted(0, 5, 0, -TASKBAR / 2), RIGHT, "14:32")
	painter.drawText(clock.adjusted(0, TASKBAR / 2 - 5, 0, 0), RIGHT, "10/12/2026")


def start_icon(painter: QPainter, center: QPointF) -> None:
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(0, 120, 215))
	for dx, dy in ((-1, -1), (0, -1), (-1, 0), (0, 0)):
		painter.drawRoundedRect(QRectF(center.x() + 11 * dx + 0.5, center.y() + 11 * dy + 0.5, 10, 10), 1.5, 1.5)


def search_icon(painter: QPainter, center: QPointF) -> None:
	painter.setPen(QPen(QColor(220, 220, 230), 2))
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.drawEllipse(center + QPointF(-2, -2), 7, 7)
	painter.drawLine(center + QPointF(3, 3), center + QPointF(8, 8))


def folder_icon(painter: QPainter, center: QPointF) -> None:
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(232, 170, 40))
	painter.drawRoundedRect(QRectF(center.x() - 11, center.y() - 9, 10, 6), 2, 2)
	painter.setBrush(QColor(250, 200, 70))
	painter.drawRoundedRect(QRectF(center.x() - 11, center.y() - 6, 22, 16), 2.5, 2.5)


def editor_icon(painter: QPainter, center: QPointF) -> None:
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(35, 140, 230))
	painter.drawRoundedRect(QRectF(center.x() - 11, center.y() - 11, 22, 22), 5, 5)
	painter.setPen(QPen(WHITE, 2, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap, Qt.PenJoinStyle.RoundJoin))
	painter.drawPolyline([center + QPointF(-2, -5), center + QPointF(-7, 0), center + QPointF(-2, 5)])
	painter.drawPolyline([center + QPointF(2, -5), center + QPointF(7, 0), center + QPointF(2, 5)])


def chat_icon(painter: QPainter, center: QPointF) -> None:
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(88, 101, 242))
	painter.drawRoundedRect(QRectF(center.x() - 11, center.y() - 11, 22, 22), 6, 6)
	painter.setBrush(WHITE)
	painter.drawEllipse(center + QPointF(-4, 0), 2.2, 2.6)
	painter.drawEllipse(center + QPointF(4, 0), 2.2, 2.6)


def browser_icon(painter: QPainter, center: QPointF) -> None:
	ring = QConicalGradient(center, 90)
	for stop, color in ((0.0, (234, 67, 53)), (0.33, (251, 188, 5)), (0.66, (52, 168, 83)), (1.0, (234, 67, 53))):
		ring.setColorAt(stop, QColor(*color))
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(ring)
	painter.drawEllipse(center, 11, 11)
	painter.setBrush(WHITE)
	painter.drawEllipse(center, 5.5, 5.5)
	painter.setBrush(QColor(66, 133, 244))
	painter.drawEllipse(center, 4, 4)

