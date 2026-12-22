""" The pictures pasted with prompts, the files dropped for the conversations of the server and those attached to ideas. """
# Imports
import base64
import re
import uuid
from pathlib import Path

from clairechan.hub.store.database import Database
from clairechan.hub_protocol.pictures import IMAGE_TYPES

# Constants
IMAGE_NAME: re.Pattern[str] = re.compile(r"[0-9a-f]{32}\.(?:png|jpg|webp|gif)")
""" The name the hub gives a kept picture, the only one an image request may ask for. """
ATTACHMENT_NAME: re.Pattern[str] = re.compile(r"[0-9a-f]{32}")
""" The name the hub gives a file attached to an idea. """
FILE_BYTES: int = 50_000_000
""" The largest file dropped for a conversation of the server, or attached to an idea. """
FILES_BYTES: int = 2_000_000_000
""" The most the dropped files take together, and the attached ones too, past which the hub refuses new ones. """
REFUSED_SUFFIXES: frozenset[str] = frozenset({
	".exe", ".dll", ".msi", ".com", ".scr", ".sys", ".so", ".dylib", ".apk", ".iso", ".dmg", ".img",
})
""" Programs and disk images, which a session cannot read and has no reason to be given. """


# Classes
class Files(Database):
	images: Path
	""" Where the pictures pasted with prompts are kept, named by the hub. """
	files: Path
	""" Where the files dropped for a conversation of the server are kept, each in a folder named by the hub, never served. """
	attachments: Path
	""" Where the files attached to the ideas of the maps are kept, named by the hub. """

	def keep_image(self, media_type: str, data: str) -> str:
		""" Keeps a pasted picture, given in base64, and returns its name. """
		self.images.mkdir(parents=True, exist_ok=True)
		name = f"{uuid.uuid4().hex}.{IMAGE_TYPES[media_type]}"
		(self.images / name).write_bytes(base64.b64decode(data, validate=True))
		return name

	def keep_file(self, name: str, data: bytes) -> Path:
		""" Keeps a file dropped for a conversation of the server, under its own name in a folder of its own,
		and returns its absolute path, which the server's sessions read.

		Raises:
			ValueError: The file is empty, too large, a program, or past what the dropped files may take together.
		"""
		safe = re.sub(r"[^\w.\- ()]+", "_", name.replace("\\", "/").rsplit("/", 1)[-1]).strip(" .")[:120] or "file"
		if not data or len(data) > FILE_BYTES:
			raise ValueError(f"A file must hold between 1 byte and {FILE_BYTES // 1_000_000} MB.")
		if Path(safe).suffix.lower() in REFUSED_SUFFIXES:
			raise ValueError(f"A {Path(safe).suffix} file is not given to a session.")

		check_room(self.files, len(data))
		folder = (self.files / uuid.uuid4().hex).resolve()
		path = folder / safe
		if path.parent != folder:
			raise ValueError(f"Not a file name: {name}")
		folder.mkdir(parents=True)
		path.write_bytes(data)
		return path

	def keep_attachment(self, data: bytes) -> str:
		""" Keeps a file attached to an idea of a map, a program too as no session is given it, and returns its name on the hub.

		Raises:
			ValueError: The attached files take all the room they may together.
		"""
		check_room(self.attachments, len(data))
		self.attachments.mkdir(parents=True, exist_ok=True)
		name = uuid.uuid4().hex
		(self.attachments / name).write_bytes(data)
		return name

	def image(self, name: str) -> Path | None:
		""" The file of a kept picture, None for a name the hub never gave, which keeps a request out of other folders. """
		return self.images / name if IMAGE_NAME.fullmatch(name) and (self.images / name).is_file() else None

	def attachment(self, name: str) -> Path | None:
		""" The file attached to an idea under this name, None for a name the hub never gave, as `image`. """
		return self.attachments / name if ATTACHMENT_NAME.fullmatch(name) and (self.attachments / name).is_file() else None


# Functions
def check_room(folder: Path, size: int) -> None:
	""" Refuses a file of `size` bytes that would bring those of `folder` past `FILES_BYTES`.

	Raises:
		ValueError: The folder has no room for it.
	"""
	if sum(path.stat().st_size for path in folder.rglob("*") if path.is_file()) + size > FILES_BYTES:
		raise ValueError(f"The hub keeps no more files: delete some from its {folder.name} folder.")

