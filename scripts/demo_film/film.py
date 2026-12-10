""" Renders the demo film: each shot of `shots.js` sought frame by frame in a headless Chrome, then the shots joined by crossfades.

Run from the ClaireChan folder: .venv\\Scripts\\python.exe scripts/demo_film/film.py
The shots land in scripts/demo_film/out/<shot>.mp4 and the film in scripts/demo_film/out/clairechan-demo.mp4.
"""
# Imports
import base64
import subprocess
from pathlib import Path

import msgspec
from render import IDLE_PRIORITY_CLASS, Devtools, chrome, open_shot, serve

# Constants
OUT: Path = Path(__file__).with_name("out")
FPS: int = 60
LOOK: str = "look=night&font=b&who=me&caption=serif"
JOINS: list[str] = ["fade", "smoothleft", "fade", "fade", "smoothleft", "fade", "fade", "smoothleft", "fade", "fade", "fadeblack"]
""" The ffmpeg xfade transition after each shot but the last: a slide where a new gain starts, a fade elsewhere. """


# Functions
def main() -> None:
	OUT.mkdir(exist_ok=True)
	server = serve(0)
	with chrome() as page:
		open_shot(page, server.server_port, f"shot=1&{LOOK}")
		timing: object = page.evaluate("import('/film/shots.js').then((shots) => [shots.DURATIONS, shots.TRANSITION])")
		durations, transition = msgspec.convert(timing, tuple[list[float], float])
		clips: list[Path] = [
			record(page, server.server_port, shot, duration + (transition if shot < len(durations) else 0))
			for shot, duration in enumerate(durations, start=1)
		]
	server.shutdown()
	join(clips, durations, transition)


def record(page: Devtools, port: int, shot: int, seconds: float) -> Path:
	open_shot(page, port, f"shot={shot}&t=0&{LOOK}")
	out: Path = OUT / f"{shot:02d}.mp4"
	encoder = subprocess.Popen(
		["ffmpeg", "-y", "-loglevel", "error", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
			"-c:v", "libx264", "-crf", "16", "-preset", "slow", "-pix_fmt", "yuv420p", str(out)],
		stdin=subprocess.PIPE, creationflags=IDLE_PRIORITY_CLASS,
	)
	assert encoder.stdin is not None
	for frame in range(round(seconds * FPS)):
		page.evaluate(f"window.seekTo({frame / FPS}).then(() => true)")
		jpeg: str = str(page.call("Page.captureScreenshot", {"format": "jpeg", "quality": 94})["data"])
		encoder.stdin.write(base64.b64decode(jpeg))
	encoder.stdin.close()
	assert encoder.wait() == 0, f"ffmpeg failed on shot {shot}"
	print(out.name, flush=True)
	return out


def join(clips: list[Path], durations: list[float], transition: float) -> None:
	""" Crossfades each clip into the next; the k-th join starts at the sum of the first k durations, so the film lasts their sum. """
	links: list[str] = []
	previous: str = "[0:v]"
	for index, kind in enumerate(JOINS, start=1):
		label: str = f"[v{index}]"
		links.append(f"{previous}[{index}:v]xfade=transition={kind}:duration={transition}:offset={sum(durations[:index]):.3f}{label}")
		previous = label
	inputs: list[str] = [argument for clip in clips for argument in ("-i", str(clip))]
	subprocess.run(
		["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", ";".join(links), "-map", previous, "-c:v", "libx264",
			"-crf", "18", "-preset", "slow", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(OUT / "clairechan-demo.mp4")],
		check=True, creationflags=IDLE_PRIORITY_CLASS,
	)
	print("clairechan-demo.mp4", flush=True)


if __name__ == "__main__":
	main()

