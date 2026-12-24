""" The web addresses and Windows paths of a text her bubble shows, which a click opens. """
# Imports
import re

from PySide6.QtCore import QUrl

# Constants
URI: re.Pattern[str] = re.compile(
	r"https?://[^\s<>\"')\]]*[^\s<>\"')\].,;:!?]|\b[A-Za-z]:[\\/][^\s<>\"'|*?]*[^\s<>\"'|*?)\].,;:!?]",
)
""" A web address or a Windows path, without the punctuation that ends the sentence around it. """


# Functions
def links(text: str) -> list[tuple[int, int, str]]:
	""" The web addresses and Windows paths of the text, each as its span and the URL to open.

	>>> links("See https://claude.ai/code#top, or D:/x/a.py.")
	[(4, 30, 'https://claude.ai/code#top'), (35, 44, 'file:///D:/x/a.py')]
	"""
	return [
		(found.start(), found.end(), found[0] if found[0].startswith("http") else QUrl.fromLocalFile(found[0]).toString())
		for found in URI.finditer(text)
	]

