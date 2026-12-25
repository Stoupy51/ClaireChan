""" The videos and pages of a conversation, asked of the machine that holds it part by part, as the player of a client reads them. """
# Imports
import asyncio
import base64
import ipaddress
import re
import secrets
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterable
from dataclasses import dataclass
from pathlib import PureWindowsPath
from typing import TYPE_CHECKING

from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.requests import HTTPConnection

from clairechan.hub.security import inside
from clairechan.hub.store import Conversation, Device
from clairechan.hub_protocol import to_hub, to_runner, videos

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
PIECE_S: float = 30.0
""" The longest wait for a piece, which a slow upload of the machine takes a few seconds for. """
FILM_S: float = 12 * 3600.0
""" How long a film's address answers, for a player left paused. """
NEAR: int = 300
""" The most places a video is looked for in, each one a read of the machine's disk. """
ABSOLUTE: str = r"(?:[a-z]:[\\/]|~?/(?!/))"
NAMED: re.Pattern[str] = re.compile(
	rf"\A({ABSOLUTE}[^\n]*)\Z"
	rf"|[\"'`]({ABSOLUTE}[^\"'`\n]+)[\"'`]"
	rf"|\]\(<?({ABSOLUTE}[^)>\n]+)"
	rf"|(?<![\w.~:/\\-])({ABSOLUTE}[^\s\"'`<>|*?]+)",
	re.IGNORECASE,
)
""" An absolute path: a whole text, in quotes, as the target of a link, or bare and then without spaces. """
PAGE_POLICY: str = (
	"sandbox allow-scripts allow-forms allow-popups allow-popups-to-escape-sandbox; default-src 'none'; "
	"script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; media-src data: blob:; font-src data:; "
	"frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
)
""" A page a session wrote runs what it holds, with no access to the hub it is served from nor to the network. """


# Classes
@dataclass(frozen=True)
class Film:
	""" A video a device plays, at an address of its own, as a `<video>` cannot send the token. """
	device: int
	runner: str
	path: str
	size: int
	opened: float


# Functions
def add_videos(
	app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub,
	allowed: list[ipaddress.IPv4Network | ipaddress.IPv6Network],
) -> None:
	""" Gives the video at `path`, a file of the conversation's machine, an address that serves the ranges a player asks for.
	A path that is not absolute is looked for in the conversation's folder, then in those it named. """
	films: dict[str, Film] = {}

	@app.get("/api/conversations/{conversation_id}/video")
	async def video(conversation_id: str, path: str, connection: HTTPConnection) -> Response:
		if (device := authorize(connection, "client")) is None:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		conversation = hub.store.conversation(conversation_id)
		if conversation is None:
			return JSONResponse({"error": "unknown conversation"}, status_code=404)

		first = await find(hub, conversation, path)
		if isinstance(first, Response):
			return first

		now = time.time()
		for old in [key for key, film in films.items() if film.opened + FILM_S < now]:
			del films[old]
		key = secrets.token_urlsafe(32)
		films[key] = Film(device=device.id, runner=conversation.runner, path=first.path, size=first.size, opened=now)
		return JSONResponse({"url": f"/api/videos/{key}"}, headers={"Cache-Control": "no-store"})

	@app.get("/api/videos/{key}")
	async def film(key: str, connection: HTTPConnection) -> Response:
		film = films.get(key)
		revoked = {device.id for device, revoked in hub.store.devices() if revoked}
		if not connection.client or not inside(connection.client.host, allowed) or film is None or film.device in revoked:
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return answer(hub, film, connection.headers.get("range", ""))


async def find(hub: Hub, conversation: Conversation, path: str) -> to_hub.VideoPiece | Response:
	""" The size of a video and where its machine holds it, or the answer that tells why there is none. """
	near: list[str] = []
	# A full path needs no search, which reads every text of the conversation
	if not re.match(ABSOLUTE, path, re.IGNORECASE):
		# A message naming a folder and its files gets buried under the paths of later calls: those naming the file go first
		name = PureWindowsPath(path).name
		near = places(sorted(hub.store.texts(conversation.id), key=lambda text: name not in text))
	wanted = to_runner.Video(request=uuid.uuid4().hex, path=path, cwd=conversation.cwd, near=near, length=1)
	try:
		first = await ask(hub, conversation.runner, wanted)
	except ConnectionError:
		return JSONResponse({"error": "No runner is connected."}, status_code=503)
	except TimeoutError:
		return JSONResponse({"error": "The machine did not answer."}, status_code=504)

	if first.size:
		return first
	if first.data:
		return JSONResponse({"error": "That machine runs an older version, which updates once it is idle."}, status_code=503)
	return JSONResponse({"error": "No such video on that machine."}, status_code=404)


def answer(hub: Hub, film: Film, asked: str) -> Response:
	""" The bytes of a film that the `Range` header `asked` names. """
	start, end = part(asked, film.size)
	if start >= end:
		return Response(status_code=416, headers={"Content-Range": f"bytes */{film.size}"})
	headers = {"Accept-Ranges": "bytes", "Content-Length": str(end - start), "Cache-Control": "no-store"}
	if asked:
		headers["Content-Range"] = f"bytes {start}-{end - 1}/{film.size}"
	# A .mov goes under the type of an .mp4, as some browsers refuse its own without trying
	media = {".webm": "video/webm", ".html": "text/html"}.get(PureWindowsPath(film.path).suffix.lower(), "video/mp4")
	if media == "text/html":
		headers["Content-Security-Policy"] = PAGE_POLICY
	return StreamingResponse(read(hub, film, start, end), status_code=206 if asked else 200, media_type=media, headers=headers)


async def read(hub: Hub, film: Film, start: int, end: int) -> AsyncIterator[bytes]:
	""" The bytes of a film, each piece asked for once the player took the one before, so that a player that seeks or closes
	leaves nothing on its way. """
	while start < end:
		wanted = to_runner.Video(
			request=uuid.uuid4().hex, path=film.path, cwd="", start=start, length=min(videos.PIECE_BYTES, end - start),
		)
		data = base64.b64decode((await ask(hub, film.runner, wanted)).data)
		if not data:
			raise FileNotFoundError(film.path)
		yield data
		start += len(data)


async def ask(hub: Hub, runner: str, wanted: to_runner.Video) -> to_hub.VideoPiece:
	""" The piece of a video a machine answers with.

	Raises:
		ConnectionError: The machine is not connected.
		TimeoutError:    It did not answer.
	"""
	pieces = hub.videos[wanted.request] = asyncio.Queue[to_hub.VideoPiece]()
	if not await hub.send_runner(runner, wanted):
		raise ConnectionError(runner)
	return await asyncio.wait_for(pieces.get(), PIECE_S)


def part(asked: str, size: int) -> tuple[int, int]:
	""" The bytes a `Range` header asks for, the end left out, all of them without one.

	>>> part("", 100), part("bytes=0-1", 100), part("bytes=40-", 100), part("bytes=-10", 100), part("bytes=100-", 100)
	((0, 100), (0, 2), (40, 100), (90, 100), (100, 100))
	"""
	match = re.fullmatch(r"bytes=(\d*)-(\d*)", asked.strip())
	if not match or match.group() == "bytes=-":
		return 0, size
	first, last = match.groups()
	if not first:
		return max(0, size - int(last)), size
	return int(first), min(size, int(last) + 1) if last else size


def places(texts: Iterable[str]) -> list[str]:
	""" The absolute paths the texts name, in their order, each once.

	>>> places(['cd /e/Videos && ffmpeg -i "E:/Mes films/a.mp4" https://x.org/b', r"Dans `E:\\Mes films` et E:\\Rendus."])
	['/e/Videos', 'E:/Mes films/a.mp4', 'E:\\\\Mes films', 'E:\\\\Rendus']
	"""
	found: dict[str, None] = {}
	for text in texts:
		found |= dict.fromkeys(match[match.lastindex or 0].rstrip(".,;:!?)") for match in NAMED.finditer(text))
		if len(found) >= NEAR:
			break
	return list(found)[:NEAR]

