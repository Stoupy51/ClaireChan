""" Renders the demo film: the acts of `shots.js` sought frame by frame in a headless Chrome, joined under the music of `sound.py`.

Run from the ClaireChan folder: .venv\\Scripts\\python.exe scripts/demo_film/film.py [act ...]
The acts land in scripts/demo_film/out/<act>.mp4 and the film in scripts/demo_film/out/clairechan-demo.mp4.
Naming acts renders only those again, the others being taken as they are.
"""
# Imports
import base64
import os
import subprocess
import sys
from pathlib import Path

import msgspec
import sound
from render import IDLE_PRIORITY_CLASS, Devtools, chrome, open_shot, serve

# Constants
OUT: Path = Path(__file__).with_name("out")
FPS: int = 60
LOOK: str = "font=b&who=me&caption=serif"
BYTES: int = 9_600_000
""" Size the film is encoded to, GitHub refusing a video past 10 MB. """
AUDIO_KBPS: int = 128


# Functions
def main(acts: list[int]) -> None:
	OUT.mkdir(exist_ok=True)
	server = serve(0)
	with chrome() as page:
		open_shot(page, server.server_port, f"shot=1&{LOOK}")
		timing: object = page.evaluate("import('/film/shots.js').then((shots) => [shots.DURATIONS, shots.TRANSITION, shots.CUES])")
		durations, transition, cues = msgspec.convert(timing, tuple[list[float], float, list[tuple[float, str]]])
		for act in acts or range(1, len(durations) + 1):
			record(page, server.server_port, act, durations[act - 1] + (transition if act < len(durations) else 0))
	server.shutdown()
	sound.write(cues, durations, OUT / "soundtrack.wav")
	join([OUT / f"{act:02d}.mp4" for act in range(1, len(durations) + 1)], durations, transition)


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
	""" Crossfades each clip into the next; the k-th join starts at the sum of the first k durations, so the film lasts their sum.

	The video is encoded in two passes to the bitrate that fills `BYTES`, and ends on black.
	"""
	total: float = sum(durations)
	links: list[str] = []
	previous: str = "[0:v]"
	for index in range(1, len(clips)):
		label: str = f"[v{index}]"
		links.append(f"{previous}[{index}:v]xfade=transition=fade:duration={transition}:offset={sum(durations[:index]):.3f}{label}")
		previous = label
	links.append(f"{previous}fade=t=out:st={total - 0.7:.3f}:d=0.7[film]")

	inputs: list[str] = [argument for clip in clips for argument in ("-i", str(clip))]
	video: tuple[str, ...] = (
		"-filter_complex", ";".join(links), "-map", "[film]", "-c:v", "libx264", "-preset", "slower", "-pix_fmt", "yuv420p",
		"-b:v", f"{int(BYTES * 8 / total / 1000) - AUDIO_KBPS}k", "-passlogfile", str(OUT / "pass"),
	)
	audio: tuple[str, ...] = (
		"-map", f"{len(clips)}:a", "-af", "loudnorm=I=-16:TP=-2.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", f"{AUDIO_KBPS}k",
	)
	passes: tuple[tuple[str, ...], ...] = (
		("-pass", "1", "-an", "-f", "null", os.devnull),
		(*audio, "-pass", "2", "-movflags", "+faststart", str(OUT / "clairechan-demo.mp4")),
	)
	for end in passes:
		subprocess.run(
			["ffmpeg", "-y", "-loglevel", "error", *inputs, "-i", str(OUT / "soundtrack.wav"), *video, *end],
			check=True, creationflags=IDLE_PRIORITY_CLASS,
		)
	print("clairechan-demo.mp4", flush=True)


if __name__ == "__main__":
	main([int(act) for act in sys.argv[1:]])

