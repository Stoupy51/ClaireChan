""" Redraws one area of a drawing of Claire with WAI-Anima, every other pixel kept as it is.

It asks a ComfyUI listening on 127.0.0.1:8188, whose models hold the three files that `graph` names:
`uv run draw.py drawings/hello.webp drawings/shy.webp --box 520 640 960 1088 --words "own hands together in front of chest"`

She keeps her pose best when a rough shape of it is painted on the source first, whatever its quality, then redrawn at 0.65.
A feature of her face takes 0.85, a body whose seams must go 0.35. Try several seeds and keep the best.
"""
# Imports
import argparse
import json
import time
import urllib.request

import cv2
import numpy as np
from cv2.typing import MatLike

# Constants
SERVER: str = "http://127.0.0.1:8188"
CLAIRE: str = (
	"masterpiece, best quality, score_7, newest, safe, 1girl, solo, young woman, adult, long wavy coral orange hair, amber eyes, "
	"light blush, closed-mouth smile, pure white turtleneck sweater, long sleeves, navy blue overalls, round gold buttons, "
	"thin gold necklace, upper body, looking at viewer, head tilt, simple background, light gray background, clean lineart, "
	"soft shading, official art, perfect hands, five fingers, slender fingers, "
)
NEGATIVE: str = (
	"extra fingers, fused fingers, missing fingers, extra arms, extra hands, second person, child, loli, big smile, "
	"worst quality, low quality, score_1, score_2, score_3, artist name, signature, watermark, text, logo, blurry, "
	"jpeg artifacts, lowres, bad hands, extra digits, fewer digits, multiple views, nsfw"
)
CONTEXT: int = 120
""" Pixels around the box that the model sees and does not change. """
ZOOM: float = 1.4
""" How much larger than in the drawing the area is drawn, for clean hands. """
SOFTNESS: float = 5.0
""" Blur of the edge between what is redrawn and what is kept, in pixels. """


# Functions
def main() -> None:
	parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("source")
	parser.add_argument("output")
	parser.add_argument("--box", type=int, nargs=4, required=True, metavar=("LEFT", "TOP", "RIGHT", "BOTTOM"))
	parser.add_argument("--words", required=True, help="what to draw there, as tags")
	parser.add_argument("--denoise", type=float, default=0.65, help="0 keeps the source, 1 ignores it")
	parser.add_argument("--seed", type=int, default=1)
	args = parser.parse_args()

	source = cv2.imread(args.source)
	assert source is not None
	height, width = source.shape[:2]
	left, top, right, bottom = args.box
	mask = np.zeros((height, width), np.float32)
	mask[top:bottom, left:right] = 1
	mask = cv2.GaussianBlur(mask, (0, 0), SOFTNESS)[..., None]

	area = slice(max(0, top - CONTEXT), bottom + CONTEXT), slice(max(0, left - CONTEXT), right + CONTEXT)
	crop = source[area]
	size = round(crop.shape[1] * ZOOM / 16) * 16, round(crop.shape[0] * ZOOM / 16) * 16
	drawn = run(graph(
		image=upload("source.png", cv2.resize(crop, size, interpolation=cv2.INTER_CUBIC)),
		mask=upload("mask.png", cv2.resize((mask[area] * 255).round().astype(np.uint8), size)),
		words=args.words, denoise=args.denoise, seed=args.seed,
	))
	redrawn = cv2.resize(drawn, (crop.shape[1], crop.shape[0]), interpolation=cv2.INTER_AREA)
	result = source.astype(np.float32)
	result[area] += (redrawn - result[area]) * mask[area]
	# Above 100, OpenCV writes a lossless WebP
	cv2.imwrite(args.output, result.round().astype(np.uint8), [cv2.IMWRITE_WEBP_QUALITY, 101])


def graph(image: str, mask: str, words: str, denoise: float, seed: int) -> dict[str, object]:
	return {
		"model": {"class_type": "UNETLoader", "inputs": {"unet_name": "WAI-ANIMA1.safetensors", "weight_dtype": "default"}},
		"clip": {"class_type": "CLIPLoader", "inputs": {"clip_name": "qwen_3_06b_base.safetensors", "type": "stable_diffusion"}},
		"vae": {"class_type": "VAELoader", "inputs": {"vae_name": "qwen_image_vae.safetensors"}},
		"positive": {"class_type": "CLIPTextEncode", "inputs": {"text": CLAIRE + words, "clip": ["clip", 0]}},
		"negative": {"class_type": "CLIPTextEncode", "inputs": {"text": NEGATIVE, "clip": ["clip", 0]}},
		"image": {"class_type": "LoadImage", "inputs": {"image": image}},
		"latent": {"class_type": "VAEEncode", "inputs": {"pixels": ["image", 0], "vae": ["vae", 0]}},
		"mask": {"class_type": "LoadImageMask", "inputs": {"image": mask, "channel": "red"}},
		"masked": {"class_type": "SetLatentNoiseMask", "inputs": {"samples": ["latent", 0], "mask": ["mask", 0]}},
		"soft": {"class_type": "DifferentialDiffusion", "inputs": {"model": ["model", 0]}},
		"sampler": {"class_type": "KSampler", "inputs": {
			"model": ["soft", 0], "positive": ["positive", 0], "negative": ["negative", 0], "latent_image": ["masked", 0],
			"seed": seed, "steps": 24, "cfg": 4.5, "sampler_name": "euler_ancestral", "scheduler": "normal", "denoise": denoise,
		}},
		"decode": {"class_type": "VAEDecode", "inputs": {"samples": ["sampler", 0], "vae": ["vae", 0]}},
		"output": {"class_type": "PreviewImage", "inputs": {"images": ["decode", 0]}},
	}


def upload(name: str, image: MatLike) -> str:
	""" The name ComfyUI knows the picture by. """
	head = f'--part\r\nContent-Disposition: form-data; name="image"; filename="{name}"\r\nContent-Type: image/png\r\n\r\n'
	tail = '\r\n--part\r\nContent-Disposition: form-data; name="overwrite"\r\n\r\ntrue\r\n--part--\r\n'
	body = head.encode() + cv2.imencode(".png", image)[1].tobytes() + tail.encode()
	return json.loads(call("/upload/image", body, "multipart/form-data; boundary=part"))["name"]


def run(nodes: dict[str, object]) -> MatLike:
	prompt_id: str = json.loads(call("/prompt", json.dumps({"prompt": nodes}).encode()))["prompt_id"]
	while not (history := json.loads(call(f"/history/{prompt_id}"))):
		time.sleep(0.5)
	if history[prompt_id]["status"]["status_str"] != "success":
		raise RuntimeError(history[prompt_id]["status"]["messages"][-1])
	picture = history[prompt_id]["outputs"]["output"]["images"][0]
	png = call(f"/view?filename={picture['filename']}&subfolder={picture['subfolder']}&type={picture['type']}")
	image = cv2.imdecode(np.frombuffer(png, np.uint8), cv2.IMREAD_COLOR)
	assert image is not None
	return image


def call(path: str, body: bytes | None = None, content_type: str = "application/json") -> bytes:
	with urllib.request.urlopen(urllib.request.Request(SERVER + path, data=body, headers={"Content-Type": content_type})) as response:
		return response.read()


if __name__ == "__main__":
	main()

