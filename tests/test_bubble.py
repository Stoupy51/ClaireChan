""" The speech bubble's text, scrolled when it is long. """
# Imports
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest
from numpy.typing import NDArray
from PySide6.QtCore import QPointF, QUrl
from PySide6.QtGui import QFont, QImage, QPainter, QTextCursor, QTextTable
from PySide6.QtWidgets import QApplication

from clairechan.face.actions.report import Report, Slice
from clairechan.face.avatar import Avatar
from clairechan.face.bubble import FADE_CHARS, SCROLL_DELAY_S, TYPING_S, Bubble
from clairechan.face.bubble.report import SLICE_COLORS

REPLY: str = "## Why MCP\nIt is **open**, and *plain*.\n- one\n  - nested\n1. first\n2. second\n\n> quoted\n\n```\nx = 1\n```"


# Functions
def drawn(bubble: Bubble) -> NDArray[np.int_]:
	""" The darkness of each pixel of the bubble's text area, drawn offscreen on white. """
	image = QImage(420, 460, QImage.Format.Format_ARGB32)
	image.fill(0xFFFFFFFF)
	painter = QPainter(image)
	bubble.paint(painter, now=1.0, bottom=450)
	painter.end()
	area = bubble.text_area.toRect()
	pixels = np.frombuffer(image.constBits(), np.uint8).reshape(460, image.bytesPerLine())[:, : 4 * 420].reshape(460, 420, 4)
	return 255 - pixels[area.top():area.bottom(), area.left():area.right(), :3].min(axis=2).astype(np.int_)


def test_a_reply_in_markdown_shows_its_heading_bold_lists_and_code_without_their_marks(app: QApplication) -> None:
	bubble = Bubble()
	bubble.say(REPLY, now=0.0)
	bubble.revealed = 1e9
	bubble.lay_out()
	assert bubble.text.split("\n")[:5] == ["Why MCP", "It is open, and plain.", "one", "nested", "first"]
	cursor = QTextCursor(bubble.document)
	cursor.setPosition(bubble.text.index("open") + 1)
	assert cursor.charFormat().fontWeight() == QFont.Weight.Bold
	cursor.setPosition(1)
	assert bubble.document.begin().blockFormat().headingLevel() == 2
	assert cursor.charFormat().fontPointSize() > bubble.document.defaultFont().pointSizeF()
	nested = bubble.document.findBlock(bubble.text.index("nested"))
	first = bubble.document.findBlock(bubble.text.index("first"))
	assert nested.textList() and first.textList()
	assert nested.textList().format().indent() == 2
	assert first.textList().format().style().name == "ListDecimal"


def test_a_reply_types_in_its_final_layout_from_nothing_to_its_whole_text(app: QApplication) -> None:
	bubble = Bubble()
	bubble.say(REPLY, now=0.0)
	bubble.lay_out()
	height = bubble.document.size().height()
	assert drawn(bubble).max() < 60

	bubble.revealed = 10.0
	halfway = drawn(bubble)
	assert bubble.document.size().height() == height
	bubble.revealed = 1e9
	whole = drawn(bubble)
	assert halfway.max() > 150
	assert (whole > 150).sum() > 2 * (halfway > 150).sum()


def test_a_reply_streamed_in_pieces_types_on_from_where_it_was(app: QApplication) -> None:
	bubble = Bubble()
	bubble.say("**Hello** there", now=0.0)
	bubble.revealed = 5.0
	bubble.say("**Hello** there, and *more*", now=0.5)
	assert bubble.revealed == 5.0
	assert bubble.text == "Hello there, and more"


@pytest.mark.parametrize(
	"reply", ["Why MCP\nIt is open.\nAnd shared.", "Use <b>bold</b> here"], ids=["each line stays a line", "html is text"],
)
def test_a_plain_reply_is_shown_as_written(app: QApplication, reply: str) -> None:
	bubble = Bubble()
	bubble.say(reply, now=0.0)
	assert bubble.text == reply


def test_a_new_text_resizes_the_bubble_smoothly_instead_of_popping_it_out_again(app: QApplication) -> None:
	avatar = Avatar()
	image = QImage(500, 500, QImage.Format.Format_ARGB32)
	bubble = avatar.bubble

	def paint(now: float) -> None:
		painter = QPainter(image)
		bubble.paint(painter, now=now, bottom=250)
		painter.end()

	avatar.set_expression("present", bubble="Hi.")
	paint(bubble.shown_at + 1)
	small = bubble.size.width()

	shown_at = bubble.shown_at
	avatar.set_expression("present", bubble="A much longer sentence that needs a wider bubble than the first.")
	assert bubble.shown_at == shown_at
	paint(shown_at + 1.05)
	assert small < bubble.size.width() < bubble.text_width + 2 * 16


def test_a_long_text_moves_a_little_on_every_frame_instead_of_jumping_a_pixel_at_a_time(app: QApplication) -> None:
	bubble = Bubble()
	bubble.say("Je préfère ne pas enquêter sur cette personne. " * 12, now=0.0)
	bubble.revealed = 1e9

	def frame(now: float) -> NDArray[np.int_]:
		image = QImage(300, 260, QImage.Format.Format_ARGB32)
		image.fill(0xFFFFFFFF)
		painter = QPainter(image)
		painter.setRenderHints(QPainter.RenderHint.Antialiasing | QPainter.RenderHint.SmoothPixmapTransform)
		bubble.paint(painter, now, bottom=250)
		painter.end()
		pixels = np.frombuffer(image.constBits(), np.uint8).reshape(260, image.bytesPerLine())
		return pixels[110:230].astype(np.int_)

	# 4 ms of scrolling is a twentieth of a pixel: text drawn at whole pixels stays frozen for several frames, then jumps
	start = SCROLL_DELAY_S + 1.0
	frames = [frame(start + step * 0.004) for step in range(10)]
	assert min(np.abs(after - before).sum() for before, after in pairwise(frames)) > 1000



def test_a_report_shows_a_bar_and_a_colored_row_for_each_slice(app: QApplication) -> None:
	bubble = Bubble()
	slices = (Slice("Messages", "Messages", "6k", "60%", 0.6), Slice("Free space", "Free space", "4k", "40%", 0.4))
	bubble.say(Report("Context: 10k", slices), now=0.0)
	bubble.lay_out()
	html = bubble.document.toHtml()
	assert SLICE_COLORS["Messages"] in html
	assert SLICE_COLORS["Free space"] in html
	assert bubble.text == "Context: 10k\nMessages: 6k (60%)\nFree space: 4k (40%)"


def test_a_short_text_shows_at_once_and_a_long_one_within_the_typing_time(app: QApplication) -> None:
	short, long = Bubble(), Bubble()
	short.say("Yes?", now=0.0)
	long.say("a" * 300, now=0.0)
	short.type(0.3)
	long.type(TYPING_S / 2)
	assert short.revealed == len(short.text) + FADE_CHARS
	assert long.revealed < len(long.text)

	long.type(TYPING_S / 2)
	assert long.revealed >= len(long.text)


def test_a_link_in_the_text_is_found_under_the_point_it_was_drawn_at(app: QApplication) -> None:
	bubble = Bubble()
	bubble.say("Open https://claude.ai/code now", now=0.0)
	bubble.revealed = 1e9
	image = QImage(420, 200, QImage.Format.Format_ARGB32)
	painter = QPainter(image)
	bubble.paint(painter, now=1.0, bottom=150)
	painter.end()
	row = bubble.text_area.top() + 8
	assert bubble.link_at(QPointF(bubble.text_area.left() + 100, row)) == "https://claude.ai/code"
	assert bubble.link_at(QPointF(bubble.text_area.left() + 2, row)) == ""


def test_a_picture_larger_than_the_bubble_is_shown_whole_and_opened_by_a_click(app: QApplication, tmp_path: Path) -> None:
	path = tmp_path / "map.png"
	picture = QImage(1928, 600, QImage.Format.Format_RGB32)
	picture.fill(0xFF000000)
	picture.save(str(path))
	bubble = Bubble()
	bubble.say(f"![Map]({path.as_posix()})", now=0.0)
	bubble.revealed = 1e9
	assert (drawn(bubble) > 150).sum() == pytest.approx(bubble.max_text_width**2 * 600 / 1928, rel=0.05)
	assert QUrl(bubble.link_at(bubble.text_area.center())).toLocalFile() == path.as_posix()


@pytest.mark.parametrize(("reply", "shapes", "last_cell"), [
	("Voici :\n\n| Chiffre | Lettre |\n|---|---|\n| 1 | A |\n| 2 | B |\n| 3 | C |\n\nFin.", [(4, 2)], "C"),
	("| A | B |\n|---|---|\n| 1 | 2 |\n\n| C | D |\n|---|---|\n| 3 | 4 |", [(2, 2), (2, 2)], "4"),
], ids=["one table among text", "two tables apart"])
def test_a_markdown_table_is_laid_out_as_a_table_of_its_cells(
	app: QApplication, reply: str, shapes: list[tuple[int, int]], last_cell: str,
) -> None:
	bubble = Bubble()
	bubble.say(reply, now=0.0)
	bubble.revealed = 1e9
	bubble.lay_out()
	tables = [frame for frame in bubble.document.rootFrame().childFrames() if isinstance(frame, QTextTable)]
	assert [(table.rows(), table.columns()) for table in tables] == shapes
	assert tables[-1].cellAt(tables[-1].rows() - 1, 1).firstCursorPosition().block().text() == last_cell


def test_a_wider_bubble_wraps_a_long_reply_on_fewer_lines_and_a_taller_one_shows_more_of_it_at_once(app: QApplication) -> None:
	def shown(bubble: Bubble) -> tuple[float, float, float]:
		""" The width and height of the text area once the reply is typed, and how far it can scroll. """
		bubble.say("Je préfère ne pas enquêter sur cette personne. " * 12, now=0.0)
		bubble.revealed = 1e9
		image = QImage(1200, 1000, QImage.Format.Format_ARGB32)
		painter = QPainter(image)
		bubble.paint(painter, now=0.1, bottom=900)
		painter.end()
		return bubble.text_area.width(), bubble.text_area.height(), bubble.max_scroll

	default, large = Bubble(), Bubble(800, 600)
	default_width, default_height, default_scroll = shown(default)
	large_width, large_height, large_scroll = shown(large)
	assert large_width > 1.5 * default_width
	assert large_height > default_height
	assert large_scroll < default_scroll

	default.set_size(800, 600)
	assert shown(default) == (large_width, large_height, large_scroll)


def test_a_text_scrolling_when_her_bubble_is_resized_wraps_to_the_new_width(app: QApplication) -> None:
	bubble = Bubble()
	bubble.say("Je préfère ne pas enquêter sur cette personne. " * 60, now=0.0)
	bubble.revealed = 1e9
	image = QImage(1200, 1000, QImage.Format.Format_ARGB32)

	def paint() -> None:
		painter = QPainter(image)
		bubble.paint(painter, now=SCROLL_DELAY_S + 1, bottom=900)
		painter.end()

	paint()
	assert bubble.scrolled > 0
	narrow = bubble.pixmap.width()
	bubble.set_size(800, 300)
	paint()
	assert bubble.pixmap.width() > 1.5 * narrow
	assert bubble.pixmap.width() >= bubble.text_width

