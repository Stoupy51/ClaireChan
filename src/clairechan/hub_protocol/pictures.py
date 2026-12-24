""" Local pictures embedded in the Markdown of a reply, read only on the machine that wrote it. """
# Imports
import base64
import re
from pathlib import Path
from urllib.parse import unquote

from clairechan.hub_protocol.to_runner import Picture

# Constants
IMAGES: int = 4
IMAGE_CHARS: int = 8_000_000
""" Maximum length in base64, about 6 MB per picture. """
IMAGE_TYPES: dict[str, str] = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp", "image/gif": "gif"}
MARKDOWN = re.compile(r"(`{3,}+)[\s\S]*?(?:\1`*|\Z)|`[^`\n]*`|!\[(?P<alt>[^\]\n]*)\]\((?P<path>[^)\n]+)\)")


# Functions
def in_reply(text: str, folder: Path) -> dict[str, Picture]:
	images: dict[str, Picture] = {}
	for match in MARKDOWN.finditer(text):
		dest = match["path"]
		if not dest or dest in images:
			continue
		try:
			image = local_picture(folder, unquote(dest.strip().removeprefix("<").removesuffix(">")))
		except (OSError, ValueError):
			continue
		if image:
			images[dest] = image
		if len(images) == IMAGES:
			break
	return images


def local_picture(folder: Path, name: str) -> Picture | None:
	name = name.replace("\\", "/")
	if name.startswith("//") or ":" in name[2:] or ".." in Path(name).parts:
		return None
	root = folder.resolve(strict=True)
	path = (root / name).resolve(strict=True)
	if not path.is_relative_to(root) or not path.is_file():
		return None

	extension = path.suffix.lower().removeprefix(".")
	media = next((mime for mime, ext in IMAGE_TYPES.items() if extension == ext), None)
	if extension == "jpeg":
		media = "image/jpeg"
	if not media or path.stat().st_size > IMAGE_CHARS * 3 // 4:
		return None

	with path.open("rb") as file:
		data = file.read(IMAGE_CHARS * 3 // 4 + 1)
	if len(data) > IMAGE_CHARS * 3 // 4:
		return None
	signatures = {"image/png": b"\x89PNG\r\n\x1a\n", "image/jpeg": b"\xff\xd8\xff", "image/webp": b"RIFF", "image/gif": b"GIF8"}
	if not data.startswith(signatures[media]) or (media == "image/webp" and data[8:12] != b"WEBP"):
		return None
	return Picture(type=media, data=base64.b64encode(data).decode(), path=str(path))

