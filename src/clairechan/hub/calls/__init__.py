""" The voice calls: a client talks aloud with a model that speaks for the session of a conversation, and hands it the work.

A client of `CALL_URL` sends its microphone as 16-bit mono samples at `ears.RATE`, without a gap even while nobody speaks:
that sound is the clock of the call. It is told the messages of `to_caller`, and plays each line after the ones before.
"""
# Imports
import contextlib
from collections.abc import Callable
from typing import TYPE_CHECKING, Literal

from fastapi import FastAPI, WebSocket, WebSocketDisconnect
from starlette.requests import HTTPConnection

from clairechan.hub import clients, security
from clairechan.hub.calls.call import Call, Phone
from clairechan.hub.ears import Transcriber
from clairechan.hub.store import Device

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
CALL_URL: str = "/ws/call"
TAKEN: int = 4409
""" The WebSocket close code of a call another device took over. """
UNAVAILABLE: int = 4404
""" The WebSocket close code of a call to a conversation the hub does not have, or on a hub without a Claude account to talk with. """


# Functions
def add_calls(
	app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub, ears: Transcriber, phone: Phone | None,
) -> None:
	""" Serves the calls, one at a time in a conversation: the last device that calls takes it over. """

	@app.websocket(CALL_URL)
	async def call(socket: WebSocket, conversation: str, language: Literal["en", "fr"], *, resumed: bool = False) -> None:
		# Accepted before being refused, so that a browser reads why
		await socket.accept()
		if not authorize(socket, "client"):
			await socket.close(security.UNAUTHORIZED)
			return
		called = hub.store.conversation(conversation)
		if not called or not phone:
			await socket.close(UNAVAILABLE)
			return

		if former := hub.calls.get(conversation):
			with contextlib.suppress(*clients.SOCKET_ERRORS):
				await former.socket.close(TAKEN)
		current = hub.calls[conversation] = Call(hub, called, socket, language, ears, phone)
		try:
			await current.run(resumed=resumed)
		except WebSocketDisconnect:
			pass
		finally:
			await current.end()
			if hub.calls.get(conversation) is current:
				del hub.calls[conversation]

