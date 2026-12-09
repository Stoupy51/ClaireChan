""" The connection of a runner to the hub, the same for `clairechan-runner` and the PC app's core:
connecting again whenever the hub goes away, and carrying out each message it sends. """
# Imports
import asyncio
import json
import logging
from typing import Protocol, cast

from websockets.exceptions import WebSocketException

from clairechan.claude_code.stream import Image

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
RETRY_S: tuple[float, ...] = (1, 2, 5, 10, 30)
""" The waits before connecting again after the hub went away, the last one repeated. """


# Classes
class Socket(Protocol):
	async def send(self, message: str) -> None: ...


class Handler(Protocol):
	""" What stays connected to the hub as a runner: the `Runner` of `clairechan-runner`, or the PC app's core. """
	machine: str
	socket: Socket | None

	async def handle(self, message: dict[str, object]) -> None: ...

	async def connected(self) -> None:
		""" Called each time the connection to the hub opens, with `socket` set. """
		...


# Functions
def images_of(message: dict[str, object]) -> list[Image]:
	""" The pictures a prompt of the hub carries, as `{"type": media type, "data": base64}`, skipping any that lacks either.

	>>> images_of({"images": [{"type": "image/jpeg", "data": "/9j/"}]}), images_of({})
	([('image/jpeg', '/9j/')], [])
	>>> images_of({"images": [{"type": "image/png"}, "x", {"type": "image/png", "data": 4}]})
	[]
	"""
	images = message.get("images")
	if not isinstance(images, list):
		return []
	pictures = [cast(dict[str, object], image) for image in cast(list[object], images) if isinstance(image, dict)]
	return [
		(str(image["type"]), str(image["data"])) for image in pictures
		if isinstance(image.get("type"), str) and isinstance(image.get("data"), str)
	]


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
		message: object = json.loads(line)
	except ValueError:
		LOG.warning("Unreadable message from the hub: %s", line[:300])
		return
	if not isinstance(message, dict):
		LOG.warning("Unreadable message from the hub: %s", line[:300])
		return
	message = cast(dict[str, object], message)
	try:
		await runner.handle(message)
	except Exception as error:
		LOG.exception("Could not carry out the hub's %s", message.get("kind"))
		if conversation := str(message.get("conversation") or ""):
			text = f"The runner failed: {str(error) or type(error).__name__}"
			await socket.send(json.dumps({"kind": "event", "conversation": conversation, "type": "failed", "text": text}))

