""" The phone of the demo video: the hub's real page, its socket mocked by `phone.js`, shot in a headless Chrome, then held up. """
# Imports
import base64
import json
import shutil
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from cards import WHITE, ease, font
from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath, QPen
from websockets.sync.client import ClientConnection, connect

# Constants
STATIC: Path = Path(__file__).parents[2] / "src" / "clairechan" / "hub" / "static"
MOCK: Path = Path(__file__).with_name("phone.js")
CHROME: tuple[str, ...] = (r"C:\Program Files\Google\Chrome\Application\chrome.exe", "chrome", "google-chrome", "chromium")
SCENES: dict[str, int] = {"list": 844, "thread": 844, "allowed": 844, "usage": 1640}
""" What `phone.js` shows at each address, by the height of the page shot, a taller one to scroll through:
the conversations, one asking a permission, the same once allowed, and the consumption. """
SCREEN: QRectF = QRectF(0, 0, 390, 844)
""" The page on the phone's screen, in CSS pixels, under its status bar. """
STATUS: float = 44.0
CENTER: QPointF = QPointF(1290, 548)
""" Where the phone stands in the video, over a dimmed desktop. """
BEZEL: float = 13.0
ENTER_S: float = 0.55
SWAP_S: float = 0.38
IDLE_PRIORITY_CLASS: int = 0x40


# Classes
class Page(BaseHTTPRequestHandler):
	def do_GET(self) -> None:
		path = self.path.split("?")[0]
		if path == "/":
			module = '<script type="module"'
			page = (STATIC / "index.html").read_text(encoding="utf-8").replace(module, f'<script src="/mock.js"></script>{module}', 1)
			body, kind = page.encode(), "text/html"
		elif path == "/mock.js":
			body, kind = MOCK.read_bytes(), "text/javascript"
		elif path in ("/face.png", "/favicon.ico"):
			body, kind = (STATIC / "icon-192.png").read_bytes(), "image/png"
		elif path.startswith("/static/") and (file := STATIC / path.removeprefix("/static/")).is_file():
			kinds = {".js": "text/javascript", ".css": "text/css", ".png": "image/png", ".woff2": "font/woff2"}
			body, kind = file.read_bytes(), kinds.get(file.suffix, "application/octet-stream")
		else:
			self.send_error(404)
			return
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

	def ready(self) -> bool:
		result = self.call("Runtime.evaluate", {"expression": "Boolean(window.__ready)", "returnByValue": True})
		return bool(result["result"]["value"])  # pyright: ignore[reportIndexIssue, reportUnknownArgumentType]


# The cues of the screenplay change what it shows, which `draw` reads on each frame
@dataclass
class Handset:
	""" The phone as the video shows it: its scene and the one before, when it changed, its scroll and the taps on its screen. """
	shots: dict[str, QImage]
	scene: str = ""
	before: str = ""
	changed: float = -10.0
	scroll: tuple[float, float, float] = (0.0, 0.0, 1.0)
	""" How far the page scrolls, in CSS pixels, from when, in how many seconds. """
	taps: list[tuple[float, QPointF]] = field(default_factory=list[tuple[float, QPointF]])

	def show(self, scene: str, now: float) -> None:
		""" Shows the scene from its top, or takes the phone down with the page it shows for an empty one. """
		self.before, self.scene, self.changed = self.scene, scene, now
		if scene:
			self.scroll = (0.0, 0.0, 1.0)

	def draw(self, painter: QPainter, now: float) -> None:
		""" The phone over the dimmed desktop, as it rises, swaps its page or goes down. """
		up = ease((now - self.changed) / ENTER_S)
		shown = 1.0 if self.scene and self.before else up if self.scene else 1 - up if self.before else 0.0
		if shown <= 0:
			return
		painter.fillRect(QRectF(0, 0, 1920, 1080), QColor(6, 5, 12, round(150 * shown)))
		painter.save()
		painter.translate(CENTER + QPointF(0, 760 * (1 - shown)))
		painter.rotate(6 * (1 - shown))
		painter.translate(-SCREEN.width() / 2, -(SCREEN.height() + STATUS) / 2)
		body(painter)
		screen = QPainterPath()
		screen.addRoundedRect(QRectF(0, 0, SCREEN.width(), SCREEN.height() + STATUS), 44, 44)
		painter.setClipPath(screen)
		painter.fillRect(QRectF(0, 0, SCREEN.width(), SCREEN.height() + STATUS), QColor(25, 25, 25))
		self.draw_pages(painter, now)
		status_bar(painter)
		self.draw_taps(painter, now)
		painter.restore()

	def draw_pages(self, painter: QPainter, now: float) -> None:
		""" The page, sliding in over the one before from the right, or fading in over it within one conversation. """
		swap = ease((now - self.changed) / SWAP_S) if self.before and self.scene else 1.0
		fading = (self.before, self.scene) == ("thread", "allowed")
		if swap < 1:
			painter.save()
			painter.translate(0 if fading else -120 * swap, 0)
			self.draw_page(painter, self.before, 0.0)
			painter.restore()
		painter.save()
		painter.setOpacity(swap if fading else 1.0)
		painter.translate(0 if fading else SCREEN.width() * (1 - swap), 0)
		by, start, seconds = self.scroll
		self.draw_page(painter, self.scene or self.before, by * ease((now - start) / seconds))
		painter.restore()

	def draw_page(self, painter: QPainter, scene: str, scrolled: float) -> None:
		shot = self.shots[scene]
		source = QRectF(0, 2 * scrolled, shot.width(), 2 * SCREEN.height())
		painter.drawImage(QRectF(0, STATUS, SCREEN.width(), SCREEN.height()), shot, source)

	def draw_taps(self, painter: QPainter, now: float) -> None:
		""" A ring spreading from each finger's tap and fading, half a second long. """
		for at, point in self.taps:
			if 0 <= (age := now - at) < 0.5:
				radius = 12 + 26 * ease(age / 0.5)
				painter.setPen(Qt.PenStyle.NoPen)
				painter.setBrush(QColor(255, 255, 255, round(150 * (1 - age / 0.5))))
				painter.drawEllipse(point + QPointF(0, STATUS), radius, radius)


# Functions
def body(painter: QPainter) -> None:
	""" The phone around its screen: its shadow, its dark frame and the glint of its edge. """
	outer = QRectF(-BEZEL, -BEZEL, SCREEN.width() + 2 * BEZEL, SCREEN.height() + STATUS + 2 * BEZEL)
	painter.setPen(Qt.PenStyle.NoPen)
	for spread in range(1, 22):
		painter.setBrush(QColor(0, 0, 0, 8))
		painter.drawRoundedRect(outer.adjusted(-spread, -spread + 10, spread, spread + 18), 56 + spread, 56 + spread)
	painter.setBrush(QColor(14, 14, 18))
	painter.drawRoundedRect(outer, 56, 56)
	painter.setPen(QPen(QColor(90, 90, 104), 2))
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.drawRoundedRect(outer.adjusted(1, 1, -1, -1), 55, 55)
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(60, 60, 70))
	painter.drawRoundedRect(QRectF(outer.right() - 1, 150, 4, 70), 2, 2)
	painter.drawRoundedRect(QRectF(outer.left() - 3, 130, 4, 44), 2, 2)
	painter.drawRoundedRect(QRectF(outer.left() - 3, 190, 4, 44), 2, 2)


def status_bar(painter: QPainter) -> None:
	""" The time, the island, the signal and the battery over the top of the screen. """
	painter.fillRect(QRectF(0, 0, SCREEN.width(), STATUS), QColor(25, 25, 25))
	painter.setFont(font(16, QFont.Weight.DemiBold))
	painter.setPen(WHITE)
	painter.drawText(QRectF(28, 0, 80, STATUS), Qt.AlignmentFlag.AlignVCenter, "14:32")
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(QColor(0, 0, 0))
	painter.drawRoundedRect(QRectF(SCREEN.width() / 2 - 56, 10, 112, 30), 15, 15)
	painter.setBrush(WHITE)
	for bar in range(4):
		painter.drawRoundedRect(QRectF(300 + 6 * bar, 26 - 3 * bar, 4, 6 + 3 * bar), 1, 1)
	painter.setPen(QPen(WHITE, 1.4))
	painter.setBrush(Qt.BrushStyle.NoBrush)
	painter.drawRoundedRect(QRectF(334, 16, 26, 13), 4, 4)
	painter.setPen(Qt.PenStyle.NoPen)
	painter.setBrush(WHITE)
	painter.drawRoundedRect(QRectF(336.5, 18.5, 17, 8), 2, 2)


def shots() -> dict[str, QImage]:
	""" Each scene of `SCENES` in the dark theme, at the width of a phone's screen and twice its pixels.

	Raises:
		SystemExit: Chrome is not installed.
	"""
	chrome = next((path for name in CHROME if (path := shutil.which(name))), None)
	if chrome is None:
		raise SystemExit("The phone's scenes need Chrome")
	server = ThreadingHTTPServer(("127.0.0.1", 0), Page)
	server.request_queue_size = 64
	threading.Thread(target=server.serve_forever, daemon=True).start()
	with tempfile.TemporaryDirectory() as profile:
		arguments = ("--headless=new", "--disable-gpu", "--no-first-run", "--hide-scrollbars", "--disable-background-networking")
		process = subprocess.Popen(
			[chrome, *arguments, f"--user-data-dir={profile}", "--remote-debugging-port=0", "about:blank"],
			creationflags=IDLE_PRIORITY_CLASS,
		)
		try:
			return {scene: shoot(Path(profile), server.server_port, scene, height) for scene, height in SCENES.items()}
		finally:
			process.kill()
			process.wait()
			server.shutdown()


def shoot(profile: Path, port: int, scene: str, height: int) -> QImage:
	while not (active := profile / "DevToolsActivePort").exists() or len(active.read_text().splitlines()) < 2:
		time.sleep(0.1)
	debugging, path = active.read_text().splitlines()[:2]
	with connect(f"ws://127.0.0.1:{debugging}{path}", max_size=None) as browser:
		target = Devtools(browser).call("Target.createTarget", {"url": "about:blank"})["targetId"]
		with connect(f"ws://127.0.0.1:{debugging}/devtools/page/{target}", max_size=None) as socket:
			page = Devtools(socket)
			metrics: dict[str, object] = {"width": round(SCREEN.width()), "height": height, "deviceScaleFactor": 2, "mobile": True}
			page.call("Emulation.setDeviceMetricsOverride", metrics)
			page.call("Emulation.setEmulatedMedia", {"features": [{"name": "prefers-color-scheme", "value": "dark"}]})
			page.call("Page.navigate", {"url": f"http://127.0.0.1:{port}/?scene={scene}"})
			while not page.ready():
				time.sleep(0.1)
			png = page.call("Page.captureScreenshot", {"format": "png"})["data"]
		Devtools(browser).call("Target.closeTarget", {"targetId": target})
	return QImage.fromData(base64.b64decode(str(png)))

