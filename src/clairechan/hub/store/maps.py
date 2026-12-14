""" The mind maps the hub keeps: a tree of ideas per map, and the changes the page and the sessions make to it.

A map is sent as its ideas in depth-first order, so that a parent always comes before its children, and siblings in their order.
A change names ideas by their id, which whoever adds an idea gives it, so that a page shows its own change before the hub answers.
"""
# Imports
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import assert_never, dataclass_transform

import msgspec

from clairechan.hub.store.files import Files

# Constants
BRANCH_COLORS: tuple[str, ...] = ("blue", "purple", "pink", "red", "orange", "yellow", "lime", "green", "teal", "sky")
""" The colors a branch of the root takes when it has none, the least used first, so that a change recolors no other branch. """
SIDES: tuple[str, ...] = ("", "left", "right")
""" Where a branch of the root goes, empty to let the page balance the two sides. """
EDITABLE: tuple[str, ...] = ("title", "collapsed", "color", "shape", "side", "note", "image", "width")
""" The columns of an idea besides its place in the tree. """


# Classes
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


class Move(Change, tag="move"):
	""" An idea and its branch put under another parent, or elsewhere among its siblings, at `index` as `Add` places it. """
	id: str
	parent: str
	index: int = -1


class Remove(Change, tag="remove"):
	""" An idea deleted with its whole branch. """
	id: str


type AnyChange = Add | Edit | Move | Remove


class MapEntry(msgspec.Struct, frozen=True):
	""" A map as the list of maps shows it. """
	id: str
	title: str
	revision: int
	updated: float
	""" In seconds since 1970. """
	ideas: int


class MindMap(msgspec.Struct, frozen=True):
	id: str
	revision: int
	""" How many changes the map went through, which each change raises by one. """
	ideas: list[Idea]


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


class Maps(Files):
	def maps(self) -> list[MapEntry]:
		""" The maps, the last changed first. """
		rows = self.db.execute(
			"SELECT maps.id, root.title, maps.revision, maps.updated, (SELECT COUNT(*) FROM ideas WHERE map = maps.id) AS ideas "
			"FROM maps JOIN ideas AS root ON root.map = maps.id AND root.parent = '' ORDER BY maps.updated DESC",
		).fetchall()
		return [msgspec.convert(dict(row), MapEntry) for row in rows]

	def mind_map(self, map_id: str) -> MindMap | None:
		row = self.db.execute("SELECT revision FROM maps WHERE id = ?", (map_id,)).fetchone()
		if row is None:
			return None
		rows = self.db.execute(f"SELECT id, parent, {', '.join(EDITABLE)} FROM ideas WHERE map = ? ORDER BY rank", (map_id,))
		ideas = [msgspec.convert({key: value for key, value in dict(row).items() if value}, Idea, strict=False) for row in rows]
		return MindMap(id=map_id, revision=row["revision"], ideas=Tree.of(ideas).ordered())

	def create_map(self, ideas: list[Idea]) -> MindMap:
		""" A new map of these ideas, one of them the root, siblings in the order of the list.
		The branches of the root that have no color take one. """
		tree = Tree.of(ideas)
		for branch in tree.children.get(tree.children[""][0], []):
			tree.paint(branch)
		mind_map = MindMap(id=uuid.uuid4().hex, revision=0, ideas=tree.ordered())
		self.write(mind_map, time.time())
		return mind_map

	def change_map(self, map_id: str, changes: list[AnyChange]) -> tuple[int, list[AnyChange]]:
		""" Makes changes to a map, all or none, and gives back its new revision and the changes as they were made.

		Raises:
			KeyError: The hub has no such map.
			ValueError: A change cannot be made, as `Tree.apply` says.
		"""
		mind_map = self.mind_map(map_id)
		if mind_map is None:
			raise KeyError(map_id)
		tree = Tree.of(mind_map.ideas)
		made = [tree.apply(change) for change in changes]
		self.write(MindMap(id=map_id, revision=mind_map.revision + 1, ideas=tree.ordered()), time.time())
		return mind_map.revision + 1, made

	def delete_map(self, map_id: str) -> bool:
		""" Forgets a map and the pictures of its ideas, and says whether there was one. """
		pictures = [row["image"] for row in self.db.execute("SELECT image FROM ideas WHERE map = ? AND image != ''", (map_id,))]
		with self.db:
			self.db.execute("DELETE FROM ideas WHERE map = ?", (map_id,))
			found = self.db.execute("DELETE FROM maps WHERE id = ?", (map_id,)).rowcount > 0
		for name in pictures:
			if path := self.image(name):
				path.unlink(missing_ok=True)
		return found

	def write(self, mind_map: MindMap, now: float) -> None:
		""" Keeps a map whole, its ideas numbered in the order given, which is their order among their siblings. """
		rows = [msgspec.structs.asdict(idea) | {"map": mind_map.id, "rank": rank} for rank, idea in enumerate(mind_map.ideas)]
		columns = ("map", "id", "parent", "rank", *EDITABLE)
		with self.db:
			self.db.execute(
				"INSERT INTO maps (id, revision, updated) VALUES (?, ?, ?) "
				"ON CONFLICT (id) DO UPDATE SET revision = excluded.revision, updated = excluded.updated",
				(mind_map.id, mind_map.revision, now),
			)
			self.db.execute("DELETE FROM ideas WHERE map = ?", (mind_map.id,))
			self.db.executemany(
				f"INSERT INTO ideas ({', '.join(columns)}) VALUES ({', '.join(f':{name}' for name in columns)})", rows,
			)

