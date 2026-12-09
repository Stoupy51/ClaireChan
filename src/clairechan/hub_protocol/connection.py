""" The connection of a runner to the hub, the same for `clairechan-runner` and the PC app's core:
connecting again whenever the hub goes away, and carrying out each message it sends. """
# Imports
import asyncio
import json
import logging
from typing import Protocol

import msgspec
from websockets.exceptions import WebSocketException

from clairechan.claude_code.stream import Image
from clairechan.hub_protocol import to_runner

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
RETRY_S: tuple[float, ...] = (1, 2, 5, 10, 30)
""" The waits before connecting again after the hub went away, the last one repeated. """


# Classes
class Kind(msgspec.Struct):
	""" The `kind` a frame says it is, to name the message that is dropped. """
	kind: str = ""


class Socket(Protocol):
	async def send(self, message: str) -> None: ...


class Handler(Protocol):
	""" What stays connected to the hub as a runner: the `Runner` of `clairechan-runner`, or the PC app's core. """
	machine: str
	socket: Socket | None

	async def handle(self, message: to_runner.Message) -> None: ...

	async def connected(self) -> None:
		""" Called each time the connection to the hub opens, with `socket` set. """
		...


# Functions
def images_of(pictures: list[to_runner.Picture]) -> list[Image]:
	""" The pictures a prompt of the hub carries, as a session takes them.

	>>> images_of([to_runner.Picture(type="image/jpeg", data="/9j/")])
	[('image/jpeg', '/9j/')]
	"""
	return [(picture.type, picture.data) for picture in pictures]


def kind_of(line: str | bytes) -> str:
	""" The kind a frame says it is, `?` when it is no JSON object that has one.

	>>> kind_of('{"kind": "say", "text": 3}'), kind_of('{"text": "hi"}'), kind_of("hello")
	('say', '?', '?')
	"""
	try:
		return msgspec.json.decode(line, type=Kind).kind or "?"
	except msgspec.DecodeError:
		return "?"


async def serve(runner: Handler, url: str, token: str) -> None:
	""" Stays connected to the hub, connecting again whenever it goes away, and carries out what it asks. """
	from websockets.asyncio.client import connect

	failures = 0
	while True:
		try:
			async with connect(url, additional_headers={"Authorization": f"Bearer {token}"}, max_size=None) as socket:
				LOG.warning("Connected to the hub as %s", runner.machine)
				failures = 0
				runner.socket = socket
				await runner.connected()
				async for message in socket:
					await carry_out(runner, socket, message)
		except (OSError, WebSocketException) as error:
			LOG.warning("Hub unreachable (%s)", error)
		runner.socket = None
		await asyncio.sleep(RETRY_S[min(failures, len(RETRY_S) - 1)])
		failures += 1


async def carry_out(runner: Handler, socket: Socket, line: str | bytes) -> None:
	""" Carries out a message of the hub: what goes wrong ends that conversation's turn as failed, never the runner,
	only a lost connection reaching `serve`. """
	try:
		message = to_runner.DECODER.decode(line)
	except msgspec.DecodeError as error:
		LOG.warning("Dropped a message of kind %s from the hub: %s", kind_of(line), error)
		return
	try:
		await runner.handle(message)
	except Exception as error:
		LOG.exception("Could not carry out the hub's %s", kind_of(line))
		match message:
			case to_runner.About(conversation=conversation) if conversation:
				text = f"The runner failed: {str(error) or type(error).__name__}"
				await socket.send(json.dumps({"kind": "event", "conversation": conversation, "type": "failed", "text": text}))
			case _:
				pass

