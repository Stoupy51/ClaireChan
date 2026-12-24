""" The pictures of a reply in her bubble, shown whole however large they are, and opened by a click. """
# Imports
from PySide6.QtCore import QUrl
from PySide6.QtGui import QTextDocument, QTextLength


# Functions
def fit(document: QTextDocument) -> None:
	""" Keeps each picture within the width of the text, and links it to its file. """
	cursor = document.find("\ufffc")
	while not cursor.isNull():
		picture = cursor.charFormat().toImageFormat()
		if picture.isValid():
			picture.setMaximumWidth(QTextLength(QTextLength.Type.PercentageLength, 100))
			picture.setAnchor(True)
			picture.setAnchorHref(QUrl.fromUserInput(picture.name()).toString())
			cursor.setCharFormat(picture)
		cursor = document.find("\ufffc", cursor)

