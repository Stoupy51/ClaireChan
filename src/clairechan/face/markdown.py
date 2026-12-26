""" Markdown in her bubble: a reply laid out by Qt's own Markdown reader, styled like her paper, then revealed letter by letter.

The layout is final from the first letter, so that words never jump while typed: typing only turns the letters' colors
from transparent to their own, and shows a list's marker, a code block's ground or a table's borders once it reaches them.
"""
# Imports
import math
import re
from collections.abc import Callable
from dataclasses import dataclass, field

from PySide6.QtCore import Qt
from PySide6.QtGui import (
	QBrush,
	QColor,
	QFont,
	QTextBlock,
	QTextBlockFormat,
	QTextCharFormat,
	QTextCursor,
	QTextDocument,
	QTextFormat,
	QTextFrameFormat,
	QTextTable,
	QTextTableCellFormat,
)

from clairechan.face.links import links

# Constants
MARKDOWN: QTextDocument.MarkdownFeature = (
	QTextDocument.MarkdownFeature.MarkdownDialectGitHub | QTextDocument.MarkdownFeature.MarkdownNoHTML
)
""" GitHub's Markdown, its tables and bare web addresses included, with any HTML in it shown as text rather than run. """
INK: QColor = QColor(61, 57, 41)
LINK: QColor = QColor(37, 99, 235)
HEADING: QColor = QColor(150, 66, 30)
QUOTE: QColor = QColor(118, 106, 84)
CODE: QColor = QColor(122, 52, 22)
CODE_GROUND: QColor = QColor(243, 231, 216)
QUOTE_GROUND: QColor = QColor(246, 236, 222)
TABLE_BORDER: QColor = QColor(216, 207, 189)
TABLE_HEADER: QColor = QColor(240, 214, 191)
CLEAR: QColor = QColor(0, 0, 0, 0)
HEADING_POINTS: dict[int, float] = {1: 14.0, 2: 12.5}
""" The size of a heading of each level, a deeper one being bold at the size of the text. """
CODE_FONTS: list[str] = ["Consolas", "Cascadia Mono", "Courier New"]
CODE_POINTS: float = 10.0
""" The size of code, whose letters are wider than the text's. """
LINE_HEIGHT: float = 118.0
LIST_SPACING: float = 2.0
""" Pixels above and below a list's item. """
INDENT: float = 18.0
""" Pixels a list's level, or a quote, is indented by. """
OPTION_LINK: str = "clairechan:option"
OPTION: int = QTextFormat.Property.UserProperty.value
""" The link that makes a paragraph a choice of Claude's question, boxed by `bubble.options`, and the property its format gets. """
OPTION_MARGIN: float = 15.0
""" Pixels above and below such a paragraph, and half as many beside it, which its box takes a part of. """
FENCE: re.Pattern[str] = re.compile(r"^\s*(```|~~~)")
SEPARATORS: dict[int, str] = {0x2029: "\n", 0xFDD0: "\t", 0xFDD1: "\n", 0x2028: "\n"}
""" The characters Qt stands between blocks, cells and frames, as the shown text writes them, one for one. """

Span = tuple[int, int, QColor, QColor | None]
""" A run of letters with the color they end in, and the ground behind them, if any, that fades in with them. """


# Classes
# Fills as the text is laid out and counts what is shown as typing reaches it
@dataclass
class Typing:
	""" What a laid out text needs to be typed: its spans' colors, and the decorations to show as typing reaches them. """

	spans: list[Span] = field(default_factory=list[Span])
	decorations: list[tuple[int, Callable[[], None]]] = field(default_factory=list[tuple[int, Callable[[], None]]])
	""" A position of the document, and what shows a decoration that starts there, in the order of the document. """
	solid: int = 0
	""" How many letters are shown in their own color already. """
	decorated: int = 0
	""" How many decorations are shown already. """


# Functions
def render(document: QTextDocument, text: str) -> Typing:
	""" Lays `text` out in `document` as Markdown, styled like the bubble with every letter transparent, and tells how to type it. """
	document.setMarkdown(hard_breaks(text), MARKDOWN)
	document.setIndentWidth(INDENT)
	drop_empty_first_lines(document)

	typing = Typing()
	cursor = QTextCursor(document)
	block = document.begin()
	while block.isValid():
		style_block(cursor, block, typing)
		block = block.next()
	link_paths(cursor, shown_text(document))

	typing.spans = spans_of(document)
	for start, end, _, ground in typing.spans:
		paint(cursor, start, end, CLEAR, None if ground is None else CLEAR)

	for frame in document.rootFrame().childFrames():
		if isinstance(frame, QTextTable):
			style_table(cursor, frame, typing)
	typing.decorations.sort(key=lambda decoration: decoration[0])
	return typing


def reveal(document: QTextDocument, typing: Typing, revealed: float, fade: float) -> None:
	""" Shows the first `revealed` letters, the last `fade` of them fading in, and the decorations they reached. """
	length = document.characterCount() - 1
	solid = min(length, max(typing.solid, math.floor(revealed - fade)))
	head = min(length, max(solid, math.ceil(revealed)))
	cursor = QTextCursor(document)

	for start, end, ink, ground in typing.spans:
		first, last = max(start, typing.solid), min(end, solid)
		if first < last:
			paint(cursor, first, last, ink, ground)

	for position in range(solid, head):
		share = min(1.0, (revealed - position) / fade)
		span = next((span for span in typing.spans if span[0] <= position < span[1]), None)
		if span:
			paint(cursor, position, position + 1, faded(span[2], share), None if span[3] is None else faded(span[3], share))
	typing.solid = solid

	while typing.decorated < len(typing.decorations) and typing.decorations[typing.decorated][0] < head:
		typing.decorations[typing.decorated][1]()
		typing.decorated += 1


def shown_text(document: QTextDocument) -> str:
	""" The text of the document, one character per position: a block or a table's row ends in a new line, a cell in a tab.

	>>> document = QTextDocument()
	>>> document.setMarkdown("# Done\\n\\n- **one**\\n- `two`\\n\\n| a | b |\\n|---|---|\\n| 1 | 2 |", MARKDOWN)
	>>> drop_empty_first_lines(document)
	>>> shown_text(document)
	'Done\\none\\ntwo\\na\\tb\\n1\\t2\\n'
	"""
	letters = list(document.toRawText().translate(SEPARATORS))
	for frame in document.rootFrame().childFrames():
		if isinstance(frame, QTextTable):
			for row in range(frame.rows()):
				for column in range(frame.columns()):
					letters[frame.cellAt(row, column).firstPosition() - 1] = "\t" if column else "\n"
	return "".join(letters)


def plain(text: str) -> str:
	""" The text the bubble shows for the Markdown `text`, without its marks.

	>>> plain("**Done**: edited `app.py`.\\n\\n- one\\n- two")
	'Done: edited app.py.\\none\\ntwo'
	"""
	document = QTextDocument()
	document.setMarkdown(hard_breaks(text), MARKDOWN)
	return document.toPlainText().strip()


def hard_breaks(text: str) -> str:
	""" The Markdown with each end of line kept as a line break, as she writes one thought per line, code left as it is.

	>>> hard_breaks("Why\\nBecause.\\n\\nEnd"), hard_breaks("")
	('Why  \\nBecause.\\n\\nEnd', '')
	>>> hard_breaks("```\\nx\\ny\\n```\\nz")
	'```\\nx\\ny\\n```\\nz'
	"""
	lines = text.splitlines()
	fenced = False
	kept: list[str] = []
	for line, after in zip(lines, [*lines, ""][1:], strict=True):
		if FENCE.match(line):
			fenced = not fenced
		elif not fenced and line.strip() and after.strip() and not FENCE.match(after):
			line = line.rstrip() + "  "
		kept.append(line)
	return "\n".join(kept)


def style_block(cursor: QTextCursor, block: QTextBlock, typing: Typing) -> None:
	""" Styles a block as a heading, code, a quote, a list's item, a cell or a paragraph, its decorations hidden until typed. """
	cursor.setPosition(block.position())
	form = QTextBlockFormat()
	form.setLineHeight(LINE_HEIGHT, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
	letters = QTextCharFormat()
	color = style_kind(block, form, letters)
	if color is not None:
		ground(cursor, block, typing, color)

	if cursor.currentTable():
		form.setTopMargin(0.0)
		form.setBottomMargin(0.0)
	elif block.textList():
		form.setTopMargin(LIST_SPACING)
		form.setBottomMargin(LIST_SPACING)
		hide_marker(cursor, block, typing)

	cursor.mergeBlockFormat(form)
	cursor.setPosition(block.position() + block.length() - 1, QTextCursor.MoveMode.KeepAnchor)
	cursor.mergeCharFormat(letters)
	if not is_code(block):
		style_inline_code(cursor, block)


def style_kind(block: QTextBlock, form: QTextBlockFormat, letters: QTextCharFormat) -> QColor | None:
	""" Sets the formats of a heading, a line of code or a quote, and tells the ground it gets once typed, if any. """
	level = block.blockFormat().headingLevel()
	quoted = block.blockFormat().property(QTextFormat.Property.BlockQuoteLevel)
	if level:
		letters.setFontPointSize(HEADING_POINTS.get(level, block.document().defaultFont().pointSizeF()))
		letters.setFontWeight(QFont.Weight.Bold)
		letters.setForeground(HEADING)
		form.setTopMargin(8.0 if block.previous().isValid() else 0.0)
		form.setBottomMargin(2.0)
	elif is_code(block):
		code_font(letters)
		letters.setForeground(CODE)
		form.setLeftMargin(6.0)
		form.setRightMargin(6.0)
		form.setLineHeight(100.0, QTextBlockFormat.LineHeightTypes.ProportionalHeight.value)
		return CODE_GROUND
	elif quoted:
		letters.setFontItalic(True)
		letters.setForeground(QUOTE)
		form.setLeftMargin(INDENT * quoted)
		form.setRightMargin(0.0)
		return QUOTE_GROUND
	elif not (first := block.begin()).atEnd() and first.fragment().charFormat().anchorHref() == OPTION_LINK:
		letters.setAnchor(False)
		letters.setAnchorHref("")
		letters.setForeground(INK)
		form.setTopMargin(OPTION_MARGIN)
		form.setBottomMargin(OPTION_MARGIN)
		form.setLeftMargin(OPTION_MARGIN / 2)
		form.setRightMargin(OPTION_MARGIN / 2)
		form.setProperty(OPTION, True)  # noqa: FBT003 # Qt takes the value by position
	return None


def style_inline_code(cursor: QTextCursor, block: QTextBlock) -> None:
	""" Writes the inline code of a block in the font of code, as Qt only marks it as fixed pitch. """
	fragments = block.begin()
	while not fragments.atEnd():
		fragment = fragments.fragment()
		if fragment.charFormat().fontFixedPitch():
			letters = QTextCharFormat()
			code_font(letters)
			cursor.setPosition(fragment.position())
			cursor.setPosition(fragment.position() + fragment.length(), QTextCursor.MoveMode.KeepAnchor)
			cursor.mergeCharFormat(letters)
		fragments += 1


def code_font(letters: QTextCharFormat) -> None:
	letters.setFontFamilies(CODE_FONTS)
	letters.setFontPointSize(CODE_POINTS)


def drop_empty_first_lines(document: QTextDocument) -> None:
	""" Removes the empty line Qt's Markdown reader starts a table's first cell with, which pushes that cell down. """
	cursor = QTextCursor(document)
	for frame in document.rootFrame().childFrames():
		if isinstance(frame, QTextTable):
			cell = frame.cellAt(0, 0)
			cursor.setPosition(cell.firstPosition())
			if not cursor.block().length() - 1 and cell.lastPosition() > cell.firstPosition():
				cursor.deleteChar()


def is_code(block: QTextBlock) -> bool:
	""" Whether the block is a line of a code block, fenced or indented. """
	form = block.blockFormat()
	return form.hasProperty(QTextFormat.Property.BlockCodeFence) or form.nonBreakableLines()


def ground(cursor: QTextCursor, block: QTextBlock, typing: Typing, color: QColor) -> None:
	""" Gives the block a ground of `color` once typing reaches it. """
	position = block.position()

	def show() -> None:
		cursor.setPosition(position)
		form = QTextBlockFormat()
		form.setBackground(color)
		cursor.mergeBlockFormat(form)

	typing.decorations.append((position, show))


def hide_marker(cursor: QTextCursor, block: QTextBlock, typing: Typing) -> None:
	""" Hides the bullet or number of a list's item, which is drawn in the block's own format, until typing reaches it. """
	position = block.position()

	def marker(color: QColor) -> None:
		cursor.setPosition(position)
		letters = QTextCharFormat()
		letters.setForeground(color)
		cursor.mergeBlockCharFormat(letters)

	marker(CLEAR)
	typing.decorations.append((position, lambda: marker(INK)))


def link_paths(cursor: QTextCursor, text: str) -> None:
	""" Makes the web addresses and Windows paths not linked yet links, as Qt only links the web addresses it recognizes. """
	for start, end, url in links(text):
		cursor.setPosition(start)
		cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
		if cursor.charFormat().isAnchor() or is_code(cursor.block()) or cursor.blockFormat().hasProperty(OPTION):
			continue
		letters = QTextCharFormat()
		letters.setAnchor(True)
		letters.setAnchorHref(url)
		cursor.mergeCharFormat(letters)


def spans_of(document: QTextDocument) -> list[Span]:
	""" Each run of letters of one format, with the color it ends in: a link's, inline code's on its ground, or its block's. """
	spans: list[Span] = []
	block = document.begin()
	while block.isValid():
		fragments = block.begin()
		while not fragments.atEnd():
			fragment = fragments.fragment()
			letters = fragment.charFormat()
			end = fragment.position() + fragment.length()
			if letters.isAnchor():
				spans.append((fragment.position(), end, LINK, None))
			elif letters.fontFixedPitch() and not is_code(block):
				spans.append((fragment.position(), end, CODE, CODE_GROUND))
			else:
				own = letters.foreground()
				spans.append((fragment.position(), end, own.color() if own.style() != Qt.BrushStyle.NoBrush else INK, None))
			fragments += 1
		block = block.next()
	return spans


def style_table(cursor: QTextCursor, table: QTextTable, typing: Typing) -> None:
	""" Gives a table thin borders and a bold header, its borders and header's ground shown once typing reaches it. """
	form = table.format()
	form.setBorder(1.0)
	form.setBorderStyle(QTextFrameFormat.BorderStyle.BorderStyle_Solid)
	form.setBorderCollapse(True)
	form.setCellSpacing(0.0)
	form.setCellPadding(4.0)
	form.setBorderBrush(QBrush(CLEAR))
	table.setFormat(form)
	bold = QTextCharFormat()
	bold.setFontWeight(QFont.Weight.DemiBold)
	for column in range(table.columns()):
		cell = table.cellAt(0, column)
		cursor.setPosition(cell.firstPosition())
		cursor.setPosition(cell.lastPosition(), QTextCursor.MoveMode.KeepAnchor)
		cursor.mergeCharFormat(bold)

	def show() -> None:
		form.setBorderBrush(QBrush(TABLE_BORDER))
		table.setFormat(form)
		header = QTextTableCellFormat()
		header.setBackground(TABLE_HEADER)
		for column in range(table.columns()):
			cell = table.cellAt(0, column)
			cell.setFormat(header)

	typing.decorations.append((table.firstPosition(), show))


def paint(cursor: QTextCursor, start: int, end: int, ink: QColor, ground: QColor | None) -> None:
	""" Colors the letters from `start` to `end`, and their ground when they have one. """
	cursor.setPosition(start)
	cursor.setPosition(end, QTextCursor.MoveMode.KeepAnchor)
	letters = QTextCharFormat()
	letters.setForeground(ink)
	if ground is not None:
		letters.setBackground(ground)
	cursor.mergeCharFormat(letters)


def faded(color: QColor, share: float) -> QColor:
	""" `color` at `share` of its opacity. """
	return QColor(color.red(), color.green(), color.blue(), round(color.alpha() * share))

