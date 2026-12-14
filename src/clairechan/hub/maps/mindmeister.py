""" A map exported from MindMeister, as the JSON its connector gives, read into the hub's ideas. """
# Imports
import msgspec

from clairechan.hub.store.maps import Idea


# Classes
class Exported(msgspec.Struct, frozen=True, rename="camel"):
	""" An idea of the export, of which the hub keeps the tree, the titles, the collapsed branches and the notes. """
	id: int
	parent_id: int | None
	rank: int
	title: str | None = None
	is_collapsed: bool = False
	note: str | None = None


class Export(msgspec.Struct, frozen=True):
	ideas: list[Exported]


# Functions
def ideas_of(data: bytes) -> list[Idea]:
	r""" The ideas of an export, siblings in their order, the line breaks of their titles made plain.

	Raises:
		msgspec.ValidationError: The JSON holds no list of ideas of this shape.

	>>> export = b'{"ideas": [{"id": 2, "parentId": 1, "rank": 2, "title": "B"},'
	>>> export += b' {"id": 1, "parentId": null, "rank": 1, "title": "Root"},'
	>>> export += b' {"id": 3, "parentId": 1, "rank": 1, "title": "A\\r\\nsecond line", "isCollapsed": true}]}'
	>>> [(idea.id, idea.parent, idea.title, idea.collapsed) for idea in ideas_of(export)]
	[('1', '', 'Root', False), ('3', '1', 'A\nsecond line', True), ('2', '1', 'B', False)]
	"""
	exported = sorted(msgspec.json.decode(data, type=Export).ideas, key=lambda idea: idea.rank)
	return [
		Idea(
			id=str(idea.id),
			parent=str(idea.parent_id or ""),
			title=(idea.title or "").replace("\r\n", "\n").replace("\r", "\n"),
			collapsed=idea.is_collapsed,
			note=idea.note or "",
		)
		for idea in exported
	]

