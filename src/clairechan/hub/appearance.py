""" Her tool matrix, name and face as the PC tells them, which the PWA, its manifest and its icons show. """
# Imports
import base64
import binascii
import hashlib
import json
import struct
import time
from pathlib import Path
from typing import TYPE_CHECKING, cast

import stouputils as stp
from fastapi import FastAPI, Response
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from stouputils.typing import JsonDict

from clairechan.hub.push import DEFAULT_TITLE
from clairechan.hub_protocol import to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
MAX_NAME: int = 40
""" Letters of her name the hub keeps. """
MAX_FACE: int = 400_000
""" Length of the data URLs of her face and her icon the hub keeps, a 192-pixel PNG weighing a tenth of it. """
FACE_URL: str = "data:image/png;base64,"
ICON_URL: str = "data:image/x-icon;base64,"
STATIC: Path = Path(__file__).with_name("static")
""" The PWA: a page, its script and style, its manifest, its service worker and icons, without a build step. """
NOT_LOADED: frozenset[str] = frozenset({"sw.js", "bricolage-OFL.txt"})
""" What the page never loads, so that the service worker neither keeps it nor counts it in its version:
itself and the font's licence. """
ROUTES: dict[str, str] = {"index.html": "/", "manifest.webmanifest": "/manifest.webmanifest"}
""" The files of `STATIC` the hub serves at the root, which the service worker keeps under that address. """


# Functions
def matrix_file(hub: Hub) -> Path:
	return hub.store.path.with_name("matrix.json")


async def on_matrix(hub: Hub, message: JsonDict) -> None:
	""" Keeps the tool matrix the PC sent, and shows it on every client. """
	hub.matrix = {key: value for key, value in message.items() if key != "kind"} | {"at": time.time()}
	with stp.super_open(matrix_file(hub), "w") as file:
		file.write(json.dumps(hub.matrix))
	await hub.broadcast({"kind": "matrix", "matrix": hub.matrix})


def appearance_file(hub: Hub) -> Path:
	return hub.store.path.with_name("appearance.json")


async def on_appearance(hub: Hub, message: JsonDict) -> None:
	""" Keeps her name, face and icon as the PC sent them, images of reasonable size, and shows name and face to every client. """
	face = str(message.get("face") or "")
	kept = face.startswith(FACE_URL) and len(face) <= MAX_FACE
	name, skin = str(message.get("name") or "")[:MAX_NAME], str(message.get("skin") or "")
	hub.appearance = {"name": name, "skin": skin, "face": face if kept else ""}
	with stp.super_open(appearance_file(hub), "w") as file:
		file.write(json.dumps(hub.appearance))
	rename(hub)
	if callable(learn := getattr(hub.ears, "learn", None)):
		learn(message.get("glossary") or {}, correct=bool(message.get("correct")))

	# Her round icon is for the browser's tab only, so it stays out of what every client receives
	icon = str(message.get("icon") or "")
	sized = icon.startswith(ICON_URL) and len(icon) <= MAX_FACE
	try:
		ico = base64.b64decode(icon.removeprefix(ICON_URL), validate=True) if sized else b""
	except binascii.Error:
		ico = b""

	if ico:
		icon_file(hub).write_bytes(ico)
	else:
		icon_file(hub).unlink(missing_ok=True)
	if disc := largest_png(ico):
		disc_file(hub).write_bytes(disc)
	else:
		disc_file(hub).unlink(missing_ok=True)
	await hub.broadcast({"kind": "appearance", "appearance": hub.appearance})


def icon_file(hub: Hub) -> Path:
	""" Her face in a disc as the PC last sent it, an ICO the PWA's favicon shows. """
	return hub.store.path.with_name("icon.ico")


def disc_file(hub: Hub) -> Path:
	""" The largest image of `icon_file`, her face in a disc on a transparent ground, an installed PWA's icon. """
	return hub.store.path.with_name("icon.png")


def name(hub: Hub) -> str:
	""" Her name as the PC last told it, Claire's before it ever did. """
	return str(hub.appearance.get("name") or "") or DEFAULT_TITLE


def rename(hub: Hub) -> None:
	""" Tells her name to the notifications and to what else spells it. """
	if hub.notifications:
		hub.notifications.name = str(hub.appearance.get("name") or "")
	for renamed in hub.renamed:
		renamed(name(hub))


def face(hub: Hub) -> bytes | None:
	""" Her face as the PC last sent it, a PNG, None before it did. """
	face = str(hub.appearance.get("face") or "")
	if not face.startswith(FACE_URL):
		return None
	try:
		return base64.b64decode(face.removeprefix(FACE_URL), validate=True)
	except binascii.Error:
		return None


def manifest(hub: Hub) -> JsonDict:
	""" The PWA's manifest, with her name and round icon once the PC told them, which an install takes as its name and icon. """
	manifest: JsonDict = json.loads((STATIC / "manifest.webmanifest").read_text(encoding="utf-8"))
	title = name(hub)
	manifest["name"] = manifest["short_name"] = title
	manifest["description"] = str(manifest["description"]).replace(DEFAULT_TITLE, title)
	if disc_file(hub).exists():
		# A PNG's width is the first field of its IHDR chunk, right after the signature
		size = int.from_bytes(disc_file(hub).read_bytes()[16:20], "big")
		manifest["icons"] = [{"src": "/icon.png", "sizes": f"{size}x{size}", "type": "image/png", "purpose": "any"}]
	return manifest


async def set_switch(hub: Hub, message: JsonDict) -> None:
	""" Relays one switch of the matrix to the PC, which owns it and sends the matrix back; refused while the PC is away. """
	switch = to_runner.MatrixSet(path=message["path"], on=message["on"], revision=message.get("revision") or 0)
	if not await hub.send_runner("pc", switch):
		await hub.broadcast({"kind": "error", "text": "The PC is off: its tools can change only while it is connected."})


def read_matrix(path: Path) -> JsonDict | None:
	""" The copy of the PC's tool matrix the hub kept, None before the PC ever sent one or when it does not read. """
	try:
		matrix: object = json.loads(path.read_text(encoding="utf-8"))
	except (OSError, ValueError):
		return None
	return cast(JsonDict, matrix) if isinstance(matrix, dict) else None


def largest_png(ico: bytes) -> bytes:
	""" The largest image of an ICO when it is a PNG, as `skins.icon` writes them all, else nothing. """
	try:
		count = struct.unpack_from("<H", ico, 4)[0]
		entries = [struct.unpack_from("<BBBBHHII", ico, 6 + 16 * index) for index in range(count)]
	except struct.error:
		return b""
	# A width of 0 means 256 in an ICO directory
	*_, length, offset = max(entries, key=lambda entry: entry[0] or 256, default=(0, 0))
	image = ico[offset:offset + length]
	return image if image.startswith(b"\x89PNG\r\n\x1a\n") else b""


def service_worker() -> str:
	""" The service worker, preceded by the line that defines its `SHELL` and its `FILES`.
	`SHELL` changes with any file of `STATIC` the page loads, and `FILES` are those it keeps for a start without network. """
	names = sorted(path.relative_to(STATIC).as_posix() for path in STATIC.rglob("*") if path.is_file())
	names = [name for name in names if name not in NOT_LOADED]
	files = ["/", "/manifest.webmanifest", "/face.png", "/favicon.ico", *(f"/static/{name}" for name in names if name not in ROUTES)]
	digest = hashlib.sha256()
	for name in names:
		digest.update(name.encode() + b"\0" + (STATIC / name).read_bytes())
	definitions = f'const SHELL = "claire-{digest.hexdigest()[:12]}"; const FILES = {json.dumps(files)};\n'
	return definitions + (STATIC / "sw.js").read_text(encoding="utf-8")


def add_pages(app: FastAPI, hub: Hub) -> None:
	""" Serves the PWA.
	Its manifest and its icons `/face.png`, `/icon.png` and `/favicon.ico` take her name and face once the PC told them. """
	app.mount("/static", StaticFiles(directory=STATIC), name="static")

	@app.get("/")
	async def index() -> FileResponse:
		return FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

	@app.get("/manifest.webmanifest")
	async def serve_manifest() -> JSONResponse:
		return JSONResponse(manifest(hub), media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})

	@app.get("/face.png")
	async def serve_face() -> Response:
		if (png := face(hub)) is None:
			return FileResponse(STATIC / "icon-192.png", headers={"Cache-Control": "no-cache"})
		return Response(png, media_type="image/png", headers={"Cache-Control": "no-cache"})

	@app.get("/favicon.ico")
	async def favicon() -> Response:
		if not icon_file(hub).exists():
			return await serve_face()
		return FileResponse(icon_file(hub), media_type="image/x-icon", headers={"Cache-Control": "no-cache"})

	@app.get("/icon.png")
	async def disc() -> Response:
		if not disc_file(hub).exists():
			return await serve_face()
		return FileResponse(disc_file(hub), media_type="image/png", headers={"Cache-Control": "no-cache"})

	@app.get("/sw.js")
	async def serve_service_worker() -> Response:
		# At the root, so that it controls the whole site
		return Response(service_worker(), media_type="text/javascript", headers={"Cache-Control": "no-cache"})

