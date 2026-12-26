""" What the hub keeps in SQLite: the devices and their tokens, the conversations, what was said in each, and the mind maps.

`database.py` opens the file and its schema, and each other module keeps one part of it: `devices.py`, `conversations.py`,
`files.py`, `usage.py`, `session_messages.py`, `turns.py`, `works.py` and `map_history.py`,
which keeps the maps in the format of `maps.py`. `Store` is all of them on one connection. """
# Imports
from pathlib import Path

from clairechan.hub.store.conversations import CHILD_STATES, UNTOLD, Conversation
from clairechan.hub.store.devices import EXPIRING, ROLES, Device, Devices, digest
from clairechan.hub.store.files import FILE_BYTES
from clairechan.hub.store.map_history import Maps
from clairechan.hub.store.session_messages import SessionMessages
from clairechan.hub.store.turns import Turns
from clairechan.hub.store.usage import Usage
from clairechan.hub.store.works import Works

__all__: list[str] = [
	"CHILD_STATES", "EXPIRING", "FILE_BYTES", "ROLES", "UNTOLD", "Conversation", "Device", "Store", "digest",
]


# Classes
class Store(Devices, SessionMessages, Turns, Works, Usage, Maps):
	""" The hub's database, one file. """

	def __init__(self, path: Path | str, lifetime: float = 0.0) -> None:
		super().__init__(path)
		self.images = self.path.parent / "images"
		self.files = self.path.parent / "files"
		self.attachments = self.path.parent / "attachments"
		self.lifetime = lifetime

