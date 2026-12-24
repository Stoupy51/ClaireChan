""" The choices of Claude's question in her bubble, each a paragraph of its text in a box that a click picks. """
# Imports
import math
from collections.abc import Iterator, Sequence

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QPainter, QPen, QTextDocument

from clairechan.face.bubble.choices import EDGE, YES, Picked
from clairechan.face.markdown import OPTION

# Constants
PADDING: float = 5.0
""" Pixels between the lines of a choice and the top and bottom of its box. """
UNPICKED: str = "☐"
PICKED: str = "☑"
""" The marks of a choice of a question that takes several, before and after it is clicked. """
GROUND: QColor = QColor(255, 255, 255)
PICKED_GROUND: QColor = QColor(228, 245, 235)


# Functions
def boxes(document: QTextDocument, revealed: float) -> Iterator[tuple[QRectF, bool]]:
	""" The box of each choice that typing has reached, once `revealed` letters are typed, and whether it is picked. """
	block = document.begin()
	while block.isValid() and block.position() < revealed:
		if block.blockFormat().hasProperty(OPTION):
			lines = document.documentLayout().blockBoundingRect(block)
			box = QRectF(1, lines.top() - PADDING, document.textWidth() - 2, lines.height() + 2 * PADDING)
			yield box, block.text().startswith(PICKED)
		block = block.next()


def height(document: QTextDocument) -> float:
	""" The height of the document, down to the bottom of its last box, which goes past its last line. """
	return max(document.size().height(), *(box.bottom() + 1 for box, _ in boxes(document, math.inf)), 0)


def draw(painter: QPainter, document: QTextDocument, revealed: float) -> None:
	""" The document over the boxes of its choices, if any. """
	painter.save()
	for box, picked in boxes(document, revealed):
		painter.setPen(QPen(YES if picked else EDGE, 1.6))
		painter.setBrush(PICKED_GROUND if picked else GROUND)
		painter.drawRoundedRect(box, 10, 10)
	painter.restore()
	document.drawContents(painter)


def under(document: QTextDocument, revealed: float, point: QPointF, picks: Sequence[Picked]) -> Picked | None:
	""" What the choice whose box holds `point`, in the coordinates of the document, gives of `picks`, which follow the choices. """
	shown = zip(boxes(document, revealed), picks, strict=False)
	return next((pick for (box, _), pick in shown if box.contains(point)), None)


def continues(text: str, previous: str) -> bool:
	""" Whether `text` goes on from `previous`, or is the same question with other choices ticked.

	>>> continues("☑ Tests", "☐ Tests"), continues("Done.", "Do"), continues("Do", "Done.")
	(True, True, False)
	"""
	return text.replace(PICKED, UNPICKED).startswith(previous.replace(PICKED, UNPICKED))

