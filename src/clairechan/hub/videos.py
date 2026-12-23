""" The videos of a conversation, asked of the machine that holds it and passed on to a client as they arrive. """
# Imports
import asyncio
import base64
import mimetypes
import uuid
from collections.abc import AsyncIterator, Callable
from typing import TYPE_CHECKING

from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse, StreamingResponse
from starlette.requests import HTTPConnection

from clairechan.hub.store import Device
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
PIECE_S: float = 30.0
""" The longest wait for the next piece, which a slow upload of the machine takes a few seconds for. """


# Functions
def add_videos(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Serves the video at `path`, a file of the conversation's machine, relative to its folder when not absolute. """
	@app.get("/api/conversations/{conversation_id}/video")
	async def video(conversation_id: str, path: str, connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		conversation = hub.store.conversation(conversation_id)
		if conversation is None:
			return JSONResponse({"error": "unknown conversation"}, status_code=404)

		request = uuid.uuid4().hex
		pieces = hub.videos[request] = asyncio.Queue[to_hub.VideoPiece]()
		if not await hub.send_runner(conversation.runner, to_runner.Video(request=request, path=path, cwd=conversation.cwd)):
			return JSONResponse({"error": "No runner is connected."}, status_code=503)

		# The first piece tells whether there is a video before the answer starts
		try:
			first = await asyncio.wait_for(pieces.get(), PIECE_S)
		except TimeoutError:
			return JSONResponse({"error": "The machine did not answer."}, status_code=504)
		if not first.data:
			return JSONResponse({"error": "No such video on that machine."}, status_code=404)

		async def body() -> AsyncIterator[bytes]:
			piece = first
			yield base64.b64decode(piece.data)
			while piece.more:
				piece = await asyncio.wait_for(pieces.get(), PIECE_S)
				yield base64.b64decode(piece.data)

		return StreamingResponse(body(), media_type=mimetypes.guess_type(path)[0], headers={"Cache-Control": "no-store"})

