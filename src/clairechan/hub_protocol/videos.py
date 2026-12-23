""" The videos a conversation names, which the machine that holds it sends the hub piece by piece. """
# Imports
from __future__ import annotations

import asyncio
import base64
import contextlib
from collections.abc import Iterator
from pathlib import Path
from typing import TYPE_CHECKING

from websockets.exceptions import WebSocketException

from clairechan.claude_code import HOME
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub_protocol.connection import Socket

# Constants
SUFFIXES: tuple[str, ...] = (".mp4", ".webm", ".mov", ".m4v")
""" What is sent, which a browser plays. """
PIECE_BYTES: int = 4 * 1024 * 1024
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
	""" The video the message asks for, cut in pieces, a single empty one when this machine holds no such video. """
	path = Path(message.cwd or HOME) / Path(message.path).expanduser()
	size = path.stat().st_size if path.suffix.lower() in SUFFIXES and path.is_file() else 0
	if not size:
		yield to_hub.VideoPiece(request=message.request, data="", more=False)
		return
	with path.open("rb") as file:
		for start in range(0, size, PIECE_BYTES):
			data = base64.b64encode(file.read(PIECE_BYTES)).decode()
			yield to_hub.VideoPiece(request=message.request, data=data, more=start + PIECE_BYTES < size)

