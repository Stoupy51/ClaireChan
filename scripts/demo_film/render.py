""" Renders the style frames of the demo film: each shot of `film/shots.js` in each look and font pairing, shot by a headless Chrome.

Run from the ClaireChan folder: .venv\\Scripts\\python.exe scripts/demo_film/render.py [shot ...] [night|day] [a|b|c]
The frames land in scripts/demo_film/frames/<shot>-<look>-<font>[-<character>].webp.
`--serve` only serves the pages, to open them in a browser.
"""
# Imports
import base64
import io
import json
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Generator
from contextlib import contextmanager, suppress
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from itertools import product
from pathlib import Path

from PIL import Image
from websockets.sync.client import ClientConnection, connect

# Constants
HERE: Path = Path(__file__).parent
ROOT: Path = HERE.parents[1]
STATIC: Path = ROOT / "src" / "clairechan" / "hub" / "static"
SKIN: Path = ROOT / "src" / "clairechan" / "content" / "skins" / "claire"
FRAMES: Path = HERE / "frames"
SHOTS: range = range(1, 13)
LOOKS: tuple[str, ...] = ("night", "day")
PEOPLE: dict[int, tuple[str, ...]] = dict.fromkeys((3, 4, 5), ("man", "woman", "me"))
""" The shots that show the user, rendered once per character; their frames end with the character's name. """
FONTS: tuple[str, ...] = ("a", "b", "c")
KINDS: dict[str, str] = {
	".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".webp": "image/webp", ".woff2": "font/woff2",
	".html": "text/html", ".cast": "application/x-asciicast", ".json": "application/json", ".svg": "image/svg+xml",
}
IDLE_PRIORITY_CLASS: int = 0x40


# Classes
class Page(BaseHTTPRequestHandler):
	""" The hub's real page at /, its socket mocked by film/hub_mock.js, the film under /film/ and Claire's skin under /skin/. """

	def do_GET(self) -> None:
		path: str = self.path.split("?")[0]
		file: Path | None = (
			HERE / path.removeprefix("/film/") if path.startswith("/film/")
			else SKIN / path.removeprefix("/skin/") if path.startswith("/skin/")
			else STATIC / path.removeprefix("/static/") if path.startswith("/static/")
			else SKIN / "idle.png" if path == "/face.png"
			else None
		)
		if path == "/":
			module = '<script type="module"'
			page: str = (STATIC / "index.html").read_text(encoding="utf-8")
			self.answer(page.replace(module, f'<script src="/film/hub_mock.js"></script>{module}', 1).encode(), "text/html")
			return
		if file is None or not file.is_file():
			self.send_error(404)
			return
		self.answer(file.read_bytes(), KINDS.get(file.suffix, "application/octet-stream"))

	def answer(self, body: bytes, kind: str) -> None:
		self.send_response(200)
		self.send_header("Content-Type", kind)
		self.send_header("Content-Length", str(len(body)))
		self.end_headers()
		self.wfile.write(body)

	def log_message(self, format: str, *args: object) -> None:
		pass


class Devtools:
	""" A page of Chrome driven over its DevTools socket. """

	def __init__(self, socket: ClientConnection) -> None:
		self.socket, self.sent = socket, 0

	def call(self, method: str, params: dict[str, object] | None = None) -> dict[str, object]:
		self.sent += 1
		self.socket.send(json.dumps({"id": self.sent, "method": method, "params": params or {}}))
		while (message := json.loads(self.socket.recv(timeout=60))).get("id") != self.sent:
			pass
		assert "error" not in message, message
		return message["result"]

	def evaluate(self, expression: str) -> object:
		result = self.call("Runtime.evaluate", {"expression": expression, "returnByValue": True, "awaitPromise": True})
		return result["result"]["value"]  # pyright: ignore[reportIndexIssue, reportUnknownVariableType]


# Functions
def main(shots: list[int], looks: list[str], fonts: list[str], caption: str, *, serve_only: bool) -> None:
	server = serve(8765 if serve_only else 0)
	if serve_only:
		print(f"http://127.0.0.1:{server.server_port}/film/index.html?shot=1&look=night&font=a")
		threading.Event().wait()
	FRAMES.mkdir(exist_ok=True)
	with chrome() as page:
		for shot, look, font in product(shots, looks, fonts):
			for who in PEOPLE.get(shot, ("",)):
				name: str = "-".join(filter(None, (f"{shot:02d}", look, font, who, "" if caption == "serif" else caption)))
				query: str = f"shot={shot}&look={look}&font={font}&who={who or 'me'}&caption={caption}"
				open_shot(page, server.server_port, query)
				shoot(page, FRAMES / f"{name}.webp")
	server.shutdown()


def serve(port: int) -> ThreadingHTTPServer:
	server = ThreadingHTTPServer(("127.0.0.1", port), Page)
	threading.Thread(target=server.serve_forever, daemon=True).start()
	return server


@contextmanager
def chrome() -> Generator[Devtools]:
	""" A page of a headless Chrome at idle priority, 1920x1080, closed on exit. """
	executable: str = shutil.which("chrome") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
	with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as profile:
		arguments = (
			"--headless=new", "--no-first-run", "--hide-scrollbars", "--disable-background-networking", "--force-color-profile=srgb",
			f"--user-data-dir={profile}", "--remote-debugging-port=0", "about:blank",
		)
		process = subprocess.Popen([executable, *arguments], creationflags=IDLE_PRIORITY_CLASS)
		try:
			yield open_page(Path(profile))
		finally:
			process.kill()
			process.wait()


def open_page(profile: Path) -> Devtools:
	active: Path = profile / "DevToolsActivePort"
	lines: list[str] = []
	while len(lines) < 2:
		time.sleep(0.2)
		# Chrome holds the file locked while it writes it
		with suppress(OSError):
			lines = active.read_text().splitlines()
	debugging, path = lines[:2]
	browser = Devtools(connect(f"ws://127.0.0.1:{debugging}{path}", max_size=None))
	target = browser.call("Target.createTarget", {"url": "about:blank"})["targetId"]
	page = Devtools(connect(f"ws://127.0.0.1:{debugging}/devtools/page/{target}", max_size=None))
	page.call("Emulation.setDeviceMetricsOverride", {"width": 1920, "height": 1080, "deviceScaleFactor": 1, "mobile": False})
	return page


def open_shot(page: Devtools, port: int, query: str) -> None:
	page.call("Page.navigate", {"url": f"http://127.0.0.1:{port}/film/index.html?{query}"})
	deadline: float = time.monotonic() + 30
	while page.evaluate("window.__ready === true") is not True:
		assert time.monotonic() < deadline, f"{query} never got ready"
		time.sleep(0.1)


def shoot(page: Devtools, out: Path) -> None:
	png: str = str(page.call("Page.captureScreenshot", {"format": "png"})["data"])
	Image.open(io.BytesIO(base64.b64decode(png))).convert("RGB").save(out, quality=86, method=6)
	print(out.name, flush=True)


if __name__ == "__main__":
	arguments: list[str] = sys.argv[1:]
	shots: list[int] = [int(shot) for shot in arguments if shot.isdigit()] or list(SHOTS)
	looks: list[str] = [look for look in LOOKS if look in arguments] or list(LOOKS)
	fonts: list[str] = [font for font in FONTS if font in arguments] or list(FONTS)
	main(shots, looks, fonts, "sans" if "sans" in arguments else "serif", serve_only="--serve" in arguments)

