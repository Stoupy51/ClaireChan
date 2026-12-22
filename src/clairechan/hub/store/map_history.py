""" The maps the hub keeps: each as it is now, as it was when the hub began its history, and every batch of changes since,
with its time and the device that made it, so that a map reads as it was at any revision. """
# Imports
import time
import uuid

import msgspec

from clairechan.hub.store.files import Files
from clairechan.hub.store.maps import AnyChange, Idea, MapEntry, MindMap, Tree

# Constants
BIN_S: float = 30 * 24 * 3600
""" How long a deleted map stays in the bin, where it can be restored. """


# Classes
class Version(msgspec.Struct, frozen=True):
	""" A moment of a map's history: where it starts, or a batch of changes. """
	revision: int
	at: float
	""" In seconds since 1970. """
	device: str
	""" The device that made the batch: a page's, or the machine of a session. Empty for the start. """
	changes: int


class Maps(Files):
	def maps(self) -> list[MapEntry]:
		""" The maps, the last changed first. """
		rows = self.db.execute(
			"SELECT maps.id, COALESCE(json_extract(root.data, '$.title'), '') AS title, maps.revision, maps.updated, maps.deleted, "
			"(SELECT COUNT(*) FROM ideas WHERE map = maps.id) AS ideas "
			"FROM maps JOIN ideas AS root ON root.map = maps.id AND root.rank = 0 ORDER BY maps.updated DESC",
		).fetchall()
		return [msgspec.convert(dict(row), MapEntry) for row in rows]

	def mind_map(self, map_id: str) -> MindMap | None:
		row = self.db.execute("SELECT revision FROM maps WHERE id = ?", (map_id,)).fetchone()
		if row is None:
			return None
		rows = self.db.execute("SELECT data FROM ideas WHERE map = ? ORDER BY rank", (map_id,))
		return MindMap(id=map_id, revision=row["revision"], ideas=[msgspec.json.decode(row["data"], type=Idea) for row in rows])

	def create_map(self, ideas: list[Idea]) -> MindMap:
		""" A new map of these ideas, one of them the root, siblings in the order of the list.
		The branches of the root that have no color take one. """
		tree = Tree.of(ideas)
		for branch in tree.children.get(tree.children[""][0], []):
			tree.paint(branch)
		mind_map, now = MindMap(id=uuid.uuid4().hex, revision=0, ideas=tree.ordered()), time.time()
		with self.db:
			self.write(mind_map, now)
			self.db.execute(
				"INSERT INTO map_starts (map, revision, at, ideas) VALUES (?, 0, ?, ?)",
				(mind_map.id, now, msgspec.json.encode(mind_map.ideas).decode()),
			)
		return mind_map

	def change_map(self, map_id: str, changes: list[AnyChange], device: str, batch: str = "") -> tuple[int, list[AnyChange]]:
		""" Makes changes to a map, all or none, and gives back its new revision and the changes as they were made.
		A `batch` made before, which a page that never got the answer sends again, gives the revision it made and no change.

		Raises:
			KeyError: The hub has no such map.
			ValueError: A change cannot be made, as `Tree.apply` says.
		"""
		mind_map = self.mind_map(map_id)
		if mind_map is None:
			raise KeyError(map_id)
		made_before = "SELECT revision FROM map_changes WHERE map = ? AND batch = ? AND batch != ''"
		if row := self.db.execute(made_before, (map_id, batch)).fetchone():
			return row["revision"], []

		tree = Tree.of(mind_map.ideas)
		made = [tree.apply(change) for change in changes]
		revision, now = mind_map.revision + 1, time.time()
		with self.db:
			self.write(MindMap(id=map_id, revision=revision, ideas=tree.ordered()), now)
			self.db.execute(
				"INSERT INTO map_changes (map, revision, at, device, changes, batch) VALUES (?, ?, ?, ?, ?, ?)",
				(map_id, revision, now, device, msgspec.json.encode(made).decode(), batch),
			)
		return revision, made

	def history(self, map_id: str) -> list[Version]:
		""" The revisions a map can be read at, the oldest first. """
		rows = self.db.execute(
			"SELECT revision, at, '' AS device, 0 AS changes FROM map_starts WHERE map = ? UNION ALL "
			"SELECT revision, at, device, json_array_length(changes) FROM map_changes WHERE map = ? ORDER BY revision",
			(map_id, map_id),
		)
		return [msgspec.convert(dict(row), Version) for row in rows]

	def past_map(self, map_id: str, revision: int) -> MindMap | None:
		""" A map as it was at a revision of its `history`, None when that revision is not in it. """
		start = self.db.execute(
			"SELECT map_starts.revision, ideas, maps.revision AS last FROM map_starts JOIN maps ON maps.id = map WHERE map = ?",
			(map_id,),
		).fetchone()
		if start is None or not start["revision"] <= revision <= start["last"]:
			return None
		tree = Tree.of(msgspec.json.decode(start["ideas"], type=list[Idea]))
		rows = self.db.execute(
			"SELECT changes FROM map_changes WHERE map = ? AND revision > ? AND revision <= ? ORDER BY revision",
			(map_id, start["revision"], revision),
		)
		for row in rows:
			for change in msgspec.json.decode(row["changes"], type=list[AnyChange]):
				tree.apply(change)
		return MindMap(id=map_id, revision=revision, ideas=tree.ordered())

	def delete_map(self, map_id: str) -> bool:
		""" Puts a map in the bin, says whether it was in use, and forgets for good the maps in the bin for `BIN_S`. """
		now = time.time()
		with self.db:
			found = self.db.execute("UPDATE maps SET deleted = ? WHERE id = ? AND deleted = 0", (now, map_id)).rowcount > 0
		for row in self.db.execute("SELECT id FROM maps WHERE deleted > 0 AND deleted < ?", (now - BIN_S,)).fetchall():
			self.forget_map(row["id"])
		return found

	def restore_map(self, map_id: str) -> bool:
		""" Takes a map out of the bin, and says whether it was there. """
		with self.db:
			return self.db.execute("UPDATE maps SET deleted = 0 WHERE id = ? AND deleted > 0", (map_id,)).rowcount > 0

	def forget_map(self, map_id: str) -> None:
		""" Forgets a map, its history, and the pictures and files of its ideas that no other map shows, as a pasted branch does. """
		mind_map = self.mind_map(map_id)
		ideas = mind_map.ideas if mind_map else []
		held = {name for idea in ideas for name in (idea.image, *(file.file for file in idea.files)) if name}
		with self.db:
			for table in ("ideas", "map_starts", "map_changes"):
				self.db.execute(f"DELETE FROM {table} WHERE map = ?", (map_id,))
			self.db.execute("DELETE FROM maps WHERE id = ?", (map_id,))
		for name in held:
			shared = self.db.execute("SELECT 1 FROM ideas WHERE instr(data, ?)", (name,)).fetchone()
			if not shared and (path := self.image(name) or self.attachment(name)):
				path.unlink(missing_ok=True)

	def write(self, mind_map: MindMap, now: float) -> None:
		""" Keeps a map whole, its ideas numbered in the order given, the root first.
		The caller commits, with the history of the change. """
		self.db.execute(
			"INSERT INTO maps (id, revision, updated) VALUES (?, ?, ?) "
			"ON CONFLICT (id) DO UPDATE SET revision = excluded.revision, updated = excluded.updated",
			(mind_map.id, mind_map.revision, now),
		)
		self.db.execute("DELETE FROM ideas WHERE map = ?", (mind_map.id,))
		self.db.executemany(
			"INSERT INTO ideas (map, rank, data) VALUES (?, ?, ?)",
			[(mind_map.id, rank, msgspec.json.encode(idea).decode()) for rank, idea in enumerate(mind_map.ideas)],
		)

