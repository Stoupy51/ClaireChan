""" The format of a mind map, a tree of ideas, and of the changes the page and the sessions make to it, which `map_history.py` keeps.

A map is sent as its ideas in depth-first order, so that a parent always comes before its children, and siblings in their order.
A change names ideas by their id, which whoever adds an idea gives it, so that a page shows its own change before the hub answers.
"""
# Imports
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import assert_never, dataclass_transform

import msgspec

# Constants
BRANCH_COLORS: tuple[str, ...] = ("blue", "purple", "pink", "red", "orange", "yellow", "lime", "green", "teal", "sky")
""" The colors a branch of the root takes when it has none, the least used first, so that a change recolors no other branch. """
SIDES: tuple[str, ...] = ("", "left", "right")
""" Where a branch of the root goes, empty to let the page balance the two sides. """


# Classes
class Comment(msgspec.Struct, frozen=True, omit_defaults=True):
	""" A comment on an idea. """
	text: str
	at: float = 0
	""" In seconds since 1970, 0 when whoever wrote it did not tell. """
	by: str = ""
	""" Who wrote it, empty for the user. """


class Attachment(msgspec.Struct, frozen=True):
	""" A file attached to an idea, a video among others. """
	file: str
	""" The name the hub gave it, served at /api/map-files/<file>. """
	name: str
	type: str
	""" Its media type, as the browser that sent it told. """
	size: int
	""" In bytes. """


class Link(msgspec.Struct, frozen=True, omit_defaults=True):
	""" A connection from an idea to another anywhere in the map, not drawn while the map lacks the other. """
	to: str
	label: str = ""
	color: str = ""
	""" As the color of an idea, empty for a neutral line. """
	arrows: str = ""
	""" "both" or "none", empty for one toward the other idea. """


class Idea(msgspec.Struct, frozen=True, kw_only=True, omit_defaults=True):
	""" An idea of a map, its fields empty for the look the page gives it by default. """
	id: str = ""
	parent: str = ""
	""" Empty for the root, whose title is the map's. """
	title: str = ""
	""" Markdown on one or more lines. """
	collapsed: bool = False
	color: str = ""
	""" A name of the page's palette or a #rrggbb color, empty for its branch's. """
	shape: str = ""
	""" "plain", "line", "rect", "rounded" or "pill", empty for the one its depth gives. """
	side: str = ""
	""" One of `SIDES`, read only on a branch of the root. """
	note: str = ""
	""" Markdown. """
	image: str = ""
	""" The name the hub gave its picture, served at /api/images/<name>. """
	width: int = 0
	""" In CSS pixels, the text wrapping inside it, 0 for as wide as the text up to the page's maximum. """
	icons: str = ""
	""" Emoji shown before the title, one after another. """
	boundary: str = ""
	""" A frame drawn around the idea and its branch: a color as `color` takes, "auto" for the branch's, empty for none. """
	at: tuple[int, int] | None = None
	""" Where a floating idea lies, its middle in CSS pixels from the root's, read only on a branch of the root.
	None for an idea the layout places. """
	task: str = ""
	""" "todo" or "done", empty for an idea that is no task. """
	due: str = ""
	""" The day a task is due, as YYYY-MM-DD. """
	comments: tuple[Comment, ...] = ()
	files: tuple[Attachment, ...] = ()
	links: tuple[Link, ...] = ()
	theme: str = ""
	""" The look of the whole map, read only on the root as `line` and `font`: "ocean", "forest", "candy", "night" or "mono". """
	line: str = ""
	""" How the branches are drawn: "curved" or "straight", empty for angular. """
	font: str = ""
	""" "serif", "rounded", "hand" or "mono", empty for the page's. """


# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class Change(msgspec.Struct, frozen=True, tag_field="op"):
	""" A change to a map. """


class Add(Change, tag="add"):
	""" A new idea, at `index` among its siblings, last when it is -1 or past them. An empty id is given one by the hub. """
	idea: Idea
	index: int = -1


class Edit(Change, tag="edit"):
	""" New values for the fields of an idea it names, the others left as they are. """
	id: str
	title: str | msgspec.UnsetType = msgspec.UNSET
	collapsed: bool | msgspec.UnsetType = msgspec.UNSET
	color: str | msgspec.UnsetType = msgspec.UNSET
	shape: str | msgspec.UnsetType = msgspec.UNSET
	side: str | msgspec.UnsetType = msgspec.UNSET
	note: str | msgspec.UnsetType = msgspec.UNSET
	image: str | msgspec.UnsetType = msgspec.UNSET
	width: int | msgspec.UnsetType = msgspec.UNSET
	icons: str | msgspec.UnsetType = msgspec.UNSET
	boundary: str | msgspec.UnsetType = msgspec.UNSET
	at: tuple[int, int] | msgspec.UnsetType | None = msgspec.UNSET
	task: str | msgspec.UnsetType = msgspec.UNSET
	due: str | msgspec.UnsetType = msgspec.UNSET
	comments: tuple[Comment, ...] | msgspec.UnsetType = msgspec.UNSET
	files: tuple[Attachment, ...] | msgspec.UnsetType = msgspec.UNSET
	links: tuple[Link, ...] | msgspec.UnsetType = msgspec.UNSET
	theme: str | msgspec.UnsetType = msgspec.UNSET
	line: str | msgspec.UnsetType = msgspec.UNSET
	font: str | msgspec.UnsetType = msgspec.UNSET


class Move(Change, tag="move"):
	""" An idea and its branch put under another parent, or elsewhere among its siblings, at `index` as `Add` places it. """
	id: str
	parent: str
	index: int = -1


class Remove(Change, tag="remove"):
	""" An idea deleted with its whole branch. """
	id: str


type AnyChange = Add | Edit | Move | Remove
EDITABLE: tuple[str, ...] = tuple(name for name in Edit.__struct_fields__ if name != "id")
""" The fields of an idea besides its place in the tree. """


class MapEntry(msgspec.Struct, frozen=True):
	""" A map as the list of maps shows it. """
	id: str
	title: str
	revision: int
	updated: float
	""" In seconds since 1970. """
	ideas: int
	deleted: float = 0
	""" When it went to the bin, in seconds since 1970, 0 for a map in use. """


class MindMap(msgspec.Struct, frozen=True):
	id: str
	revision: int
	""" How many changes the map went through, which each change raises by one. """
	ideas: list[Idea]

	def sketch(self) -> MindMap:
		""" What drawing the map small takes: its ideas under short ids, without their notes, comments, files and connections. """
		short = {idea.id: str(rank) for rank, idea in enumerate(self.ideas)} | {"": ""}
		return msgspec.structs.replace(self, ideas=[
			msgspec.structs.replace(idea, id=short[idea.id], parent=short[idea.parent], note="", comments=(), files=(), links=())
			for idea in self.ideas
		])


# Changed by `apply`, one change after another
@dataclass
class Tree:
	""" A map's ideas as a change edits them, each parent's children in their order. """
	ideas: dict[str, Idea]
	children: dict[str, list[str]] = field(default_factory=dict[str, list[str]])

	@classmethod
	def of(cls, ideas: list[Idea]) -> Tree:
		tree = cls({idea.id: idea for idea in ideas})
		for idea in ideas:
			tree.children.setdefault(idea.parent, []).append(idea.id)
		return tree

	def apply(self, change: AnyChange) -> AnyChange:
		""" Makes a change, given back as it was made: with the id the hub gave a new idea, and the color a branch of the root took.

		Raises:
			ValueError: The change names an idea the map lacks, adds one it has, moves one into its own branch
				or moves or removes the root.
		"""
		match change:
			case Add(idea=idea, index=index):
				idea = msgspec.structs.replace(idea, id=idea.id or uuid.uuid4().hex)
				if idea.id in self.ideas or idea.parent not in self.ideas:
					raise ValueError(f"Cannot add {idea.id} under {idea.parent}: the id is taken or the parent missing.")
				self.ideas[idea.id] = idea
				self.place(idea.id, idea.parent, index)
				return Add(idea=self.ideas[idea.id], index=index)
			case Edit(id=idea_id):
				fields = {name: value for name in EDITABLE if (value := getattr(change, name)) is not msgspec.UNSET}
				self.ideas[idea_id] = msgspec.structs.replace(self.idea(idea_id), **fields)
				self.paint(idea_id)
				return msgspec.structs.replace(change, color=self.ideas[idea_id].color) if "color" in fields else change
			case Move(id=idea_id, parent=parent, index=index):
				if not self.idea(idea_id).parent or idea_id in self.lineage(parent):
					raise ValueError(f"Cannot move {idea_id} under {parent}: it is the root or the new parent is in its branch.")
				self.children[self.ideas[idea_id].parent].remove(idea_id)
				self.ideas[idea_id] = msgspec.structs.replace(self.ideas[idea_id], parent=parent)
				self.place(idea_id, parent, index)
				return change
			case Remove(id=idea_id):
				if not self.idea(idea_id).parent:
					raise ValueError("The root of a map is removed with the map.")
				self.children[self.ideas[idea_id].parent].remove(idea_id)
				for gone in list(self.branch(idea_id)):
					del self.ideas[gone]
					self.children.pop(gone, None)
				return change
			case _:
				assert_never(change)

	def idea(self, idea_id: str) -> Idea:
		if idea_id not in self.ideas:
			raise ValueError(f"The map has no idea {idea_id}.")
		return self.ideas[idea_id]

	def place(self, idea_id: str, parent: str, index: int) -> None:
		siblings = self.children.setdefault(parent, [])
		siblings.insert(len(siblings) if index < 0 else index, idea_id)
		self.paint(idea_id)

	def paint(self, idea_id: str) -> None:
		""" Gives a branch of the root that has no color the one its siblings use the least. """
		idea = self.ideas[idea_id]
		if idea.color or not idea.parent or self.ideas[idea.parent].parent:
			return
		used = [self.ideas[sibling].color for sibling in self.children[idea.parent]]
		color = min(BRANCH_COLORS, key=used.count)
		self.ideas[idea_id] = msgspec.structs.replace(self.ideas[idea_id], color=color)

	def lineage(self, idea_id: str) -> Iterator[str]:
		""" The idea, then its parent, up to the root. """
		while idea_id:
			yield self.idea(idea_id).id
			idea_id = self.ideas[idea_id].parent

	def branch(self, idea_id: str) -> Iterator[str]:
		""" The idea and all below it, depth first. """
		yield idea_id
		for child in self.children.get(idea_id, []):
			yield from self.branch(child)

	def ordered(self) -> list[Idea]:
		root = self.children[""][0]
		return [self.ideas[idea_id] for idea_id in self.branch(root)]

