""" The devices of a test of the hub: its runners and what they receive, and the ears it is given. """
# Imports
from collections.abc import Iterable

import msgspec
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from stouputils.typing import JsonDict

from clairechan.hub_protocol import SUBPROTOCOL, to_hub, to_runner


# Functions
def ears(audio: bytes) -> tuple[str, str]:
	""" Stands in for Whisper, hearing the recording's bytes as text. """
	return audio.decode(), "fr"


def runner(client: TestClient, token: str) -> WebSocketTestSession:
	return client.websocket_connect("/ws/runner", headers={"Authorization": f"Bearer {token}"}, subprotocols=[SUBPROTOCOL])


def receive_until(socket: WebSocketTestSession, kind: str, event: str = "") -> JsonDict:
	""" The next message of a kind, skipping the others. With an `event` kind, the next `event` message that tells one,
	given as the step it holds. """
	while True:
		message: JsonDict = socket.receive_json()
		if message["kind"] == kind and (not event or message["event"]["kind"] == event):
			return message["event"] if event else message


def send(socket: WebSocketTestSession, frame: to_hub.Frame) -> None:
	""" What a runner tells the hub, written as the wire carries it. """
	socket.send_text(to_hub.ENCODER.encode(frame).decode())


def copied(pieces: Iterable[to_runner.Copy | to_hub.Uncopy]) -> list[to_runner.Copy]:
	""" The pieces of files among what a sender gives, its `uncopy` left out. """
	return [piece for piece in pieces if isinstance(piece, to_runner.Copy)]


def decoded(message: JsonDict) -> to_runner.Message:
	""" What the hub sent, as JSON, read as a runner reads it. """
	return to_runner.DECODER.decode(msgspec.json.encode(message))

