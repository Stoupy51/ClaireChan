""" The idea of a mind map each conversation works on, as its session said it or the user corrected it. """
# Imports
import time

import msgspec

from clairechan.hub.store.database import Database


# Classes
class Work(msgspec.Struct, frozen=True):
	""" The idea of a mind map a conversation works on. """
	map: str
	idea: str
	at: float
	""" When it was said, in seconds since 1970. """


class Works(Database):
	def works(self) -> dict[str, Work]:
		""" What each conversation works on, by its id. The map or the idea may be gone since. """
		rows = self.db.execute("SELECT conversation, map, idea, at FROM works")
		return {row["conversation"]: Work(row["map"], row["idea"], row["at"]) for row in rows}

	def set_work(self, conversation_id: str, map_id: str, idea: str) -> None:
		with self.db:
			self.db.execute(
				"INSERT OR REPLACE INTO works (conversation, map, idea, at) VALUES (?, ?, ?, ?)",
				(conversation_id, map_id, idea, time.time()),
			)

	def forget_work(self, conversation_id: str) -> None:
		with self.db:
			self.db.execute("DELETE FROM works WHERE conversation = ?", (conversation_id,))

