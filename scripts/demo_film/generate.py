""" Generates the film's pictures with WAI-Anima through a running ComfyUI, then cuts the characters out with rembg's anime model.

Run with ComfyUI's Python, ComfyUI listening on 127.0.0.1:8188 (started with --reserve-vram 3):
D:\\advanced_desktop\\.cache\\comfyui\\ComfyUI\\.venv\\Scripts\\python.exe scripts/demo_film/generate.py
Every try is kept in scripts/demo_film/generated/, named after its picture and seed; the VRAM is freed after the batch.
"""
# Imports
import json
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

from PIL import Image
from rembg import new_session, remove

# Constants
SERVER: str = "http://127.0.0.1:8188"
OUT: Path = Path(__file__).with_name("generated")
STYLE: str = "masterpiece, best quality, score_7, newest, clean anime illustration, soft shading, glossy hair, detailed eyes"
NEGATIVE: str = (
	"worst quality, low quality, score_1, score_2, score_3, artist name, signature, watermark, text, logo, blurry, jpeg artifacts, "
	"lowres, bad hands, extra digits, fewer digits, missing fingers, multiple views, nsfw"
)
CHARACTERS: dict[str, str] = {
	"man": "1boy, solo, young man, messy black hair, grey oversized hoodie, dark jeans, white sneakers",
	"woman": "1girl, solo, young woman, short brown bob hair, round glasses, cream cardigan over a white shirt, blue jeans, sneakers",
	"me": (
		"1boy, solo, young man, slim, short brown hair swept to the side, short brown beard, stubble, mustache, blue eyes, "
		"sunglasses on head, navy blue t-shirt with a breast pocket, dark jeans, white sneakers"
	),
}
TRIES: dict[str, tuple[int, ...]] = {"man": (11,), "woman": (11,), "me": (11, 22)}
""" The seeds tried for each character. """
POSES: dict[str, str] = {
	"talk": "holding an open book in one hand, looking to the side, open mouth, talking, smile",
	"read": "holding an open book with both hands, reading, looking down at the book, calm",
}
FIGURE: str = "full body, standing, simple background, white background"


# Classes
@dataclass(frozen=True)
class Picture:
	name: str
	prompt: str
	width: int
	height: int
	seed: int
	cut_out: bool

	@property
	def path(self) -> Path:
		return OUT / f"{self.name}-{self.seed}.png"


# Functions
def pictures() -> list[Picture]:
	people: list[Picture] = [
		Picture(name=f"{who}-{pose}", prompt=f"{STYLE}, {look}, {action}, {FIGURE}", width=832, height=1216, seed=seed, cut_out=True)
		for who, look in CHARACTERS.items() for pose, action in POSES.items() for seed in TRIES[who]
	]
	room: str = (
		f"{STYLE}, scenery, no humans, cozy small apartment at night, desk with a glowing computer monitor on the right, "
		"large window with city lights, bookshelf, armchair, floor lamp, warm light, wooden floor, wide shot, anime background"
	)
	return [*people, *(Picture(name="room", prompt=room, width=1344, height=768, seed=seed, cut_out=False) for seed in (11, 22))]


def graph(picture: Picture) -> dict[str, object]:
	return {
		"1": {"class_type": "UNETLoader", "inputs": {"unet_name": "WAI-ANIMA1.safetensors", "weight_dtype": "default"}},
		"2": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_06b_base.safetensors", "type": "stable_diffusion"}},
		"3": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
		"4": {"class_type": "CLIPTextEncode", "inputs": {"text": picture.prompt, "clip": ["2", 0]}},
		"5": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE, "clip": ["2", 0]}},
		"6": {"class_type": "EmptySD3LatentImage", "inputs": {"width": picture.width, "height": picture.height, "batch_size": 1}},
		"7": {"class_type": "KSampler", "inputs": {
			"model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0], "latent_image": ["6", 0], "seed": picture.seed,
			"steps": 30, "cfg": 4.5, "sampler_name": "euler_ancestral", "scheduler": "normal", "denoise": 1.0,
		}},
		"8": {"class_type": "VAEDecode", "inputs": {"samples": ["7", 0], "vae": ["3", 0]}},
		"9": {"class_type": "SaveImage", "inputs": {"images": ["8", 0], "filename_prefix": f"film/{picture.name}-{picture.seed}"}},
	}


def post(path: str, body: dict[str, object]) -> dict[str, object]:
	request = urllib.request.Request(f"{SERVER}{path}", data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
	with urllib.request.urlopen(request) as response:
		answer: bytes = response.read()
	return json.loads(answer) if answer else {}


def generate(picture: Picture) -> Path:
	prompt_id = post("/prompt", {"prompt": graph(picture)})["prompt_id"]
	while True:
		with urllib.request.urlopen(f"{SERVER}/history/{prompt_id}") as response:
			history: dict[str, dict[str, object]] = json.loads(response.read())
		if prompt_id in history:
			break
		time.sleep(1)
	image = history[prompt_id]["outputs"]["9"]["images"][0]  # pyright: ignore[reportIndexIssue, reportUnknownVariableType]
	query: str = f"filename={image['filename']}&subfolder={image['subfolder']}&type=output"  # pyright: ignore[reportUnknownArgumentType]
	with urllib.request.urlopen(f"{SERVER}/view?{query}") as response:
		picture.path.write_bytes(response.read())
	return picture.path


def main() -> None:
	OUT.mkdir(exist_ok=True)
	made: list[tuple[Picture, Path]] = [(item, item.path if item.path.exists() else generate(item)) for item in pictures()]
	post("/free", {"unload_models": True, "free_memory": True})
	session = new_session("isnet-anime")
	for picture, path in made:
		if picture.cut_out:
			remove(Image.open(path), session=session).save(path.with_name(f"{path.stem}-cut.png"))  # pyright: ignore[reportUnknownMemberType]
		print(path.name, flush=True)


if __name__ == "__main__":
	main()

