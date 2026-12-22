""" Her skin: the sprites of a data folder `skins/<id>/`, and what its `skin.toml` tells of them.

.. code-block:: toml

	format = 1
	name = "Claire"
	author = "Stoupy51"
	license = "All rights reserved by Stoupy51"   # required, shown in the menu
	canvas = [850, 608]                          # every sprite's size in pixels, the only one format 1 takes
	face = [300, 160, 240, 240]                  # x, y, width and height of the square around her face, for her pill and icons

	[talk]                                       # the open mouths of each pose that talks, by default every <pose>_talk_*
	idle = ["idle_talk_open", "idle_talk_o", "idle_talk_wide"]

A sprite is a PNG named after its pose, such as `idle.png`, `happy_blink.png` or `idle_talk_wide.png`.
`idle`, `idle_blink` and `idle_talk_open` are required; a pose the skin lacks shows as the pose it derives from, else as `idle`.
A number after the pose makes a variant, such as `thanks_2.png` with its own `thanks_2_blink.png`: she shows one of them at random.
A skin that breaks these rules is skipped, her face tells why, and she keeps the default one.
"""
# Imports
import itertools
import random
import re
import struct
from dataclasses import dataclass, field
from pathlib import Path

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRect, QRectF, Qt
from PySide6.QtGui import QBrush, QImage, QImageReader, QImageWriter, QPainter
from stouputils.typing import JsonDict

from clairechan import modules
from clairechan.paths import APP_DATA

# Constants
DEFAULT: str = "claire"
""" The skin ClaireChan ships, and the one she shows when the skin asked for is missing or broken. """
CANVAS: tuple[int, int] = (850, 608)
""" The size of every sprite in format 1, which her bubble and her face are placed on. """
REQUIRED: tuple[str, ...] = ("idle", "idle_blink", "idle_talk_open")
FACE: tuple[int, int, int, int] = (300, 160, 240, 240)
""" Square around her face on the default skin's canvas. """
ICON_SIZES: tuple[int, ...] = (16, 32, 48, 256)
ICONS: Path = APP_DATA / "icons"
""" Her skins' icons, which her processes and her entry in the volume mixer show. """


# Classes
@dataclass(frozen=True)
class Skin:
	""" A skin that reads: where its sprites lie, who made it under what license, and how it talks. """
	id: str
	path: Path
	name: str
	author: str
	license: str
	face: QRect
	talk: dict[str, tuple[str, ...]] = field(default_factory=dict[str, tuple[str, ...]])
	""" The open mouths of each pose that talks. """
	poses: frozenset[str] = frozenset()
	""" The names of its sprites, without `.png`. """

	def sprite(self, frame: str) -> str:
		""" The sprite that shows `frame`: itself, else the pose it derives from, else `idle`.

		>>> skin = Skin("s", Path(), "S", "", "CC0", QRect(), poses=frozenset({"idle", "idle_blink", "happy"}))
		>>> skin.sprite("happy_blink"), skin.sprite("idle_blink"), skin.sprite("sad")
		('happy', 'idle_blink', 'idle')
		"""
		while frame and frame not in self.poses:
			frame = frame.rpartition("_")[0]
		return frame or "idle"

	def pick(self, pose: str) -> str:
		""" `pose` or one of its numbered variants, such as `thanks_2`, each as likely as the others. """
		return random.choice([pose, *(name for name in self.poses if re.fullmatch(rf"{pose}_\d+", name))])


# Functions
def read(folder: modules.Folder) -> Skin:
	""" The skin of a data folder.

	Raises:
		ValueError: Why the skin is broken: no license, another canvas, a required pose missing, or a sprite of another size.
	"""
	manifest = folder.manifest
	license = modules.licensed(folder)
	if tuple(manifest.get("canvas") or ()) != CANVAS:
		raise ValueError(f"its canvas is {manifest.get('canvas')}, where format 1 takes {list(CANVAS)}")

	sprites = {path.stem: path for path in folder.path.glob("*.png")}
	if missing := [pose for pose in REQUIRED if pose not in sprites]:
		raise ValueError(f"it has no {missing[0]}.png")
	for stem, path in sorted(sprites.items()):
		size = QImageReader(str(path)).size()
		if (size.width(), size.height()) != CANVAS:
			raise ValueError(f"{stem}.png is {size.width()}x{size.height()}, not {CANVAS[0]}x{CANVAS[1]}")

	return Skin(
		folder.id, folder.path, str(manifest.get("name") or folder.id), str(manifest.get("author") or ""),
		license, QRect(*face_of(manifest)), talk_of(manifest, frozenset(sprites)), frozenset(sprites),
	)


def face_of(manifest: JsonDict) -> tuple[int, int, int, int]:
	""" The square around her face the manifest gives, the default skin's when it gives none that reads. """
	values: list[object] = manifest.get("face") or []
	if len(values) == 4 and all(isinstance(value, int) for value in values):
		return (int(str(values[0])), int(str(values[1])), int(str(values[2])), int(str(values[3])))
	return FACE


def talk_of(manifest: JsonDict, poses: frozenset[str]) -> dict[str, tuple[str, ...]]:
	""" The open mouths of each pose, as the manifest's `[talk]` lists them, else every `<pose>_talk_*`, those it has only.

	>>> talk_of({}, frozenset({"idle", "idle_talk_open", "idle_talk_o", "hello", "hello_talk_wide"}))
	{'hello': ('hello_talk_wide',), 'idle': ('idle_talk_o', 'idle_talk_open')}
	>>> talk_of({"talk": {"idle": ["idle_talk_open", "idle_talk_gone"]}}, frozenset({"idle", "idle_talk_open", "idle_talk_o"}))
	{'idle': ('idle_talk_open',)}
	"""
	listed: dict[str, list[str]] = manifest.get("talk") or {}
	if not listed:
		found: dict[str, list[str]] = {}
		for pose in sorted(poses):
			if "_talk_" in pose:
				found.setdefault(pose.split("_talk_")[0], []).append(pose)
		listed = found
	talk = {pose: tuple(frame for frame in frames if frame in poses) for pose, frames in listed.items()}
	return {pose: frames for pose, frames in talk.items() if frames}


def load(id: str) -> Skin:
	""" The skin called `id`, or the default one, with a problem told, when it is missing or broken. """
	return modules.chosen("skins", id, DEFAULT, read)


def use(id: str) -> Skin:
	""" Makes the skin called `id` the one her windows show, and returns it. """
	CURRENT[:] = [load(id)]
	return CURRENT[0]


def current() -> Skin:
	""" The skin her windows show, the default one until `use` picks another. """
	if not CURRENT:
		CURRENT.append(load(DEFAULT))
	return CURRENT[0]


def available() -> list[tuple[str, str]]:
	""" The skins found, by id, with the name the menu shows, those that do not read left out. """
	return [(id, skin.name) for id, skin in modules.readable("skins", read).items()]


def face_png(skin: Skin, size: int = 192) -> bytes:
	""" Her face cropped from `idle` of `skin`, a PNG of `size` pixels a side, made without a screen, as the hub shows it. """
	return png(face_image(skin, size))


def icon(skin: Skin) -> bytes:
	""" Her face cropped from `idle` of `skin` into a disc, an ICO of the `ICON_SIZES` that Windows and browsers take. """
	images: list[bytes] = []
	for size in ICON_SIZES:
		disc = QImage(size, size, QImage.Format.Format_ARGB32_Premultiplied)
		disc.fill(Qt.GlobalColor.transparent)
		painter = QPainter(disc)
		painter.setRenderHint(QPainter.RenderHint.Antialiasing)
		painter.setPen(Qt.PenStyle.NoPen)
		painter.setBrush(QBrush(face_image(skin, size)))
		painter.drawEllipse(QRectF(0, 0, size, size))
		painter.end()
		images.append(png(disc))

	header = struct.pack("<HHH", 0, 1, len(images))
	offsets = itertools.accumulate((len(image) for image in images), initial=len(header) + 16 * len(images))
	# A width or height of 0 means 256 in an ICO directory
	entries = [struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(image), offset)
		for size, image, offset in zip(ICON_SIZES, images, offsets, strict=False)]
	return header + b"".join(entries) + b"".join(images)


def icon_file(skin: Skin) -> Path:
	""" The `icon` of `skin` in her `ICONS` folder, where Windows reads it, or the built-in one when it cannot be written. """
	path = ICONS / f"{skin.id}.ico"
	ico = icon(skin)
	try:
		if not path.exists() or path.read_bytes() != ico:
			path.parent.mkdir(parents=True, exist_ok=True)
			path.write_bytes(ico)
	except OSError:
		return modules.BUILT_IN / "claire.ico"
	return path


def face_image(skin: Skin, size: int) -> QImage:
	image = QImage(str(skin.path / "idle.png")).copy(skin.face)
	return image.scaled(size, size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation)


def png(image: QImage) -> bytes:
	data = QByteArray()
	buffer = QBuffer(data)
	buffer.open(QIODevice.OpenModeFlag.WriteOnly)
	QImageWriter(buffer, QByteArray(b"PNG")).write(image)
	return bytes(data.data())


# Constants
CURRENT: list[Skin] = []
""" The skin her windows show, read as the first window needs it. """

