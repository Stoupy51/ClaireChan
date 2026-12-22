""" Builds `src/clairechan/content/skins/claire/` out of the pictures of `drawings/`.

Run `uv run build.py` in this folder, with a CUDA GPU. It is a uv project of its own, on Python 3.13, which keeps torch out of the app.

`drawings/` holds Claire as WAI-Anima drew her, 1536x1088 px on light gray, one file per gesture.
Her head is the same to the pixel in all of them, so she never changes from one sprite to the next.
`drawings/face/` holds the `FACE` box of `idle` with one feature redrawn: the closed eyes, a mouth, the eyebrows.
A sprite is a gesture with the features of its expression laid on it, cut out by ToonOut and faded at the bottom.

To add an expression, draw its gesture or its feature with `draw.py`, then add its row to `POSES`.
A name ending in a number, such as `thanks_2`, is another version of that pose, which she shows at random.
"""
# Imports
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np
from cv2.typing import MatLike

from matting import foreground, matte

# Constants
DRAWINGS: Path = Path(__file__).resolve().parent / "drawings"
SKIN: Path = Path(__file__).resolve().parents[2] / "src" / "clairechan" / "content" / "skins" / "claire"
WIDTH, HEIGHT = 850, 608
SCALED: tuple[int, int] = (864, 612)
""" Size a drawing is reduced to before it is cropped to the canvas, which puts her eyes on (382, 289) and (468, 271). """
LEFT_CROP: int = 7
FADE_ROWS: tuple[int, int] = (430, 604)
""" Canvas rows where the bottom fade starts and reaches zero. """
FACE: tuple[slice, slice] = (slice(380, 680), slice(590, 960))
""" Rows and columns of a drawing that the pictures of `drawings/face/` cover. """


# Classes
@dataclass(frozen=True)
class Pose:
	name: str
	gesture: str
	features: tuple[str, ...] = ()
	talks: tuple[str, ...] = ()
	""" Mouths she talks with, which take the place of `features`. """


POSES: list[Pose] = [
	Pose(name="idle",     gesture="idle",     talks=("open", "o", "wide")),
	Pose(name="happy",    gesture="idle",     features=("happy",)),
	Pose(name="hello",    gesture="hello",    talks=("open", "wide")),
	Pose(name="present",  gesture="present"),
	Pose(name="please",   gesture="please"),
	Pose(name="thanks",   gesture="thanks"),
	Pose(name="thanks_2", gesture="heart"),
	Pose(name="thinking", gesture="thinking", features=("smug",)),
	Pose(name="working",  gesture="working"),
	Pose(name="sad",      gesture="sad",      features=("frown", "worried")),
]


# Functions
def main() -> None:
	sprites: dict[str, MatLike] = {}
	for pose in POSES:
		drawing = read(DRAWINGS / f"{pose.gesture}.webp")
		alpha = matte(drawing)
		expressions = {
			pose.name: pose.features,
			f"{pose.name}_blink": (*pose.features, "closed"),
			**{f"{pose.name}_talk_{mouth}": (mouth,) for mouth in pose.talks},
		}
		for name, features in expressions.items():
			sprites[name] = on_canvas(foreground(with_features(drawing, features), alpha), alpha)

	for path in SKIN.glob("*.png"):
		path.unlink()
	for name, sprite in sprites.items():
		cv2.imwrite(str(SKIN / f"{name}.png"), sprite, [cv2.IMWRITE_PNG_COMPRESSION, 9])


def with_features(drawing: MatLike, features: tuple[str, ...]) -> MatLike:
	""" The drawing with her face changed by each feature, except where a hand covers it, RGB in [0, 1]. """
	image = drawing.astype(np.float32) / 255
	face, idle = image[FACE], read(DRAWINGS / "idle.webp")[FACE].astype(np.float32) / 255
	bare = (np.abs(face - idle).max(axis=2) < 0.03).astype(np.float32)
	bare = cv2.GaussianBlur(cv2.erode(bare, np.ones((3, 3), np.uint8)), (0, 0), 1)
	for feature in features:
		image[FACE] += (read(DRAWINGS / "face" / f"{feature}.webp").astype(np.float32) / 255 - idle) * bare[..., None]
	return image.clip(0, 1)


def on_canvas(colors: MatLike, alpha: MatLike) -> MatLike:
	""" The sprite as OpenCV writes it, BGRA in 8 bits. """
	layer = cv2.resize(np.dstack([colors * alpha[..., None], alpha]), SCALED, interpolation=cv2.INTER_AREA)
	layer = layer[:HEIGHT, LEFT_CROP:LEFT_CROP + WIDTH]
	opacity = layer[..., 3:]
	top, bottom = FADE_ROWS
	t = np.clip((np.arange(HEIGHT) - top) / (bottom - top), 0, 1)
	fade = (1 - t * t * (3 - 2 * t))[:, None, None]
	rgba = np.dstack([layer[..., :3] / np.maximum(opacity, 1e-6), opacity * fade]).clip(0, 1)
	return cv2.cvtColor((rgba * 255).round().astype(np.uint8), cv2.COLOR_RGBA2BGRA)


def read(path: Path) -> MatLike:
	image = cv2.imread(str(path))
	assert image is not None
	return cv2.cvtColor(image, cv2.COLOR_BGR2RGB)


if __name__ == "__main__":
	main()

