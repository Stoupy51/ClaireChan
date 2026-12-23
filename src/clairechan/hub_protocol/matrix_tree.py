""" The tool matrix as a runner tells it to the hub, from its themes down to their tools. """
# Imports
import msgspec


# Classes
class Item(msgspec.Struct, frozen=True):
	""" A group of actions or a server of the matrix, with its tools. """
	id: str
	title: str
	tools: list[str]


class Theme(msgspec.Struct, frozen=True):
	id: str
	title: str
	items: list[Item]

