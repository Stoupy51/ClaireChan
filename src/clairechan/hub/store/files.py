""" The pictures pasted with prompts and the files dropped for the conversations of the server. """
# Imports
import base64
import re
import uuid
from pathlib import Path

from clairechan.hub.store.database import Database

# Constants
IMAGE_TYPES: dict[str, str] = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
""" The pictures a prompt may carry, by media type, with the extension each is kept under. """
IMAGE_NAME: re.Pattern[str] = re.compile(r"[0-9a-f]{32}\.(?:png|jpg|webp|gif)")
""" The name the hub gives a kept picture, the only one an image request may ask for. """
FILE_BYTES: int = 50_000_000
""" The largest file dropped for a conversation of the server. """
FILES_BYTES: int = 2_000_000_000
""" The most the dropped files take together, past which the hub refuses new ones. """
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

		used = sum(path.stat().st_size for path in self.files.rglob("*") if path.is_file()) if self.files.exists() else 0
		if used + len(data) > FILES_BYTES:
			raise ValueError("The hub keeps no more dropped files: delete some from its files folder.")

		folder = (self.files / uuid.uuid4().hex).resolve()
		path = folder / safe
		if path.parent != folder:
			raise ValueError(f"Not a file name: {name}")
		folder.mkdir(parents=True)
		path.write_bytes(data)
		return path

	def image(self, name: str) -> Path | None:
		""" The file of a kept picture, None for a name the hub never gave, which keeps a request out of other folders. """
		return self.images / name if IMAGE_NAME.fullmatch(name) and (self.images / name).is_file() else None

