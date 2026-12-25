""" The videos and the pages a conversation names, which the machine that holds it sends the hub piece by piece. """
# Imports
from __future__ import annotations

import asyncio
import base64
import contextlib
import re
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from websockets.exceptions import WebSocketException

from clairechan.claude_code import HOME
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub_protocol.connection import Socket

# Constants
SUFFIXES: tuple[str, ...] = (".mp4", ".webm", ".mov", ".m4v", ".html")
""" What is sent, which a browser plays, and the pages it shows. """
PIECE_BYTES: int = 1024 * 1024
""" Small enough for a video to start and seek within a second on a home upload. """
SENDING: set[asyncio.Task[None]] = set()
""" The videos being sent, kept until done. """


# Functions
def send_soon(message: to_runner.Video, socket: Socket) -> None:
	""" Sends the video on a task of its own, so that a long one holds back nothing the hub asks meanwhile. """
	sending = asyncio.create_task(send(message, socket))
	SENDING.add(sending)
	sending.add_done_callback(SENDING.discard)


async def send(message: to_runner.Video, socket: Socket) -> None:
	""" Sends the pieces of the video, each read on a thread, as a recording may be hundreds of megabytes. """
	reading = pieces(message)
	# A lost connection ends the client's request, which it makes again
	with contextlib.suppress(WebSocketException):
		while piece := await asyncio.to_thread(next, reading, None):
			await socket.send(to_hub.ENCODER.encode(piece).decode())


def pieces(message: to_runner.Video) -> Iterator[to_hub.VideoPiece]:
	""" The part of the video the message asks for, cut in pieces, a single empty one when this machine holds no such video. """
	path = found(message)
	size = path.stat().st_size if path else 0
	if not path or not size:
		yield to_hub.VideoPiece(request=message.request, data="", more=False)
		return
	end = min(size, message.start + message.length) if message.length else size
	with path.open("rb") as file:
		file.seek(message.start)
		for start in range(message.start, end, PIECE_BYTES):
			data = base64.b64encode(file.read(min(PIECE_BYTES, end - start))).decode()
			yield to_hub.VideoPiece(request=message.request, data=data, more=start + PIECE_BYTES < end, size=size, path=str(path))


def found(message: to_runner.Video) -> Path | None:
	""" The video in the conversation's folder, else in a folder it named or beside a file it named. """
	asked = local(message.path)
	if asked.suffix.lower() not in SUFFIXES:
		return None
	near = [folder for place in map(local, message.near) for folder in (place, place.parent)]
	places = dict.fromkeys(folder / asked for folder in (Path(message.cwd or HOME), *near))
	return next((path for path in places if path.is_file()), None)


def local(path: str) -> Path:
	""" A path as a conversation writes it, which on Windows may be Git Bash's `/e/Videos` for `e:/Videos`. """
	return Path(re.sub(r"^/([a-zA-Z])(?=/)", r"\1:", path) if sys.platform == "win32" else path).expanduser()

