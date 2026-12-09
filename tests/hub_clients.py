""" The devices of a test of the hub: its runners and what they receive, and the ears it is given. """
# Imports
import msgspec
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from stouputils.typing import JsonDict

from clairechan.hub_protocol import to_runner


# Functions
def ears(audio: bytes) -> tuple[str, str]:
	""" Stands in for Whisper, hearing the recording's bytes as text. """
	return audio.decode(), "fr"


def runner(client: TestClient, token: str) -> WebSocketTestSession:
	return client.websocket_connect("/ws/runner", headers={"Authorization": f"Bearer {token}"})


def receive_until(socket: WebSocketTestSession, kind: str, event: str = "") -> JsonDict:
	""" The next message of a kind, and of an event type when given, skipping the others. """
	while True:
		message: JsonDict = socket.receive_json()
		if message["kind"] == kind and (not event or message.get("type") == event):
			return message


def decoded(message: JsonDict) -> to_runner.Message:
	""" What the hub sent, as JSON, read as a runner reads it. """
	return to_runner.DECODER.decode(msgspec.json.encode(message))

