""" The background commands of a conversation, which a client reads from the machine that holds it. """
# Imports
import asyncio
import uuid
from collections.abc import Callable
from typing import TYPE_CHECKING

import msgspec
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub.store import Device
from clairechan.hub_protocol import to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
ANSWER_S: float = 15.0
""" How long the machine has to answer, its first read of a transcript of hundreds of megabytes taking seconds. """


# Functions
def add_tasks(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Serves a conversation's background commands, with the output of the `task` a client names by its id. """
	@app.get("/api/conversations/{conversation_id}/tasks")
	async def tasks(conversation_id: str, connection: HTTPConnection, task: str = "") -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		conversation = hub.store.conversation(conversation_id)
		if conversation is None:
			return JSONResponse({"error": "unknown conversation"}, status_code=404)

		request = uuid.uuid4().hex
		asked = to_runner.Tasks(conversation=conversation_id, request=request, task=task)
		answer = hub.asked[request] = asyncio.get_running_loop().create_future()
		try:
			if not await hub.send_runner(conversation.runner, asked):
				return JSONResponse({"error": "No runner is connected."}, status_code=503)
			told = await asyncio.wait_for(answer, ANSWER_S)
		except TimeoutError:
			return JSONResponse({"error": "The machine did not answer."}, status_code=504)
		finally:
			del hub.asked[request]
		return Response(msgspec.json.encode(told), media_type="application/json", headers={"Cache-Control": "no-store"})

