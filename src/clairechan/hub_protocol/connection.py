""" The connection of a runner to the hub, the same for `clairechan-runner` and the PC app's core:
connecting again whenever the hub goes away, and carrying out each message it sends. """
# Imports
import asyncio
import contextlib
import logging
from collections.abc import Callable
from typing import TYPE_CHECKING, Protocol

import msgspec
from websockets.exceptions import WebSocketException
from websockets.typing import Subprotocol

from clairechan.claude_code.stream import Image
from clairechan.hub_protocol import SUBPROTOCOL, to_hub, to_runner, videos

if TYPE_CHECKING:
	from websockets.asyncio.client import ClientConnection

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.runner")
RETRY_S: tuple[float, ...] = (1, 2, 5, 10, 30)
""" The waits before connecting again after the hub went away, the last one repeated. """
REASON_WAIT_S: float = 2.0
""" How long a hub that does not speak this version has to say so before the connection is closed on it. """


# Classes
class Socket(Protocol):
	async def send(self, message: str) -> None: ...


class Handler(Protocol):
	""" What stays connected to the hub as a runner: the `Runner` of `clairechan-runner`, or the PC app's core. """
	machine: str
	socket: Socket | None

	@property
	def loop(self) -> asyncio.AbstractEventLoop | None:
		""" The loop the connection runs on, None before it first opened. """
		...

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


async def serve(runner: Handler, url: str, token: str, on_outdated: Callable[[], object] = lambda: None) -> None:
	""" Stays connected to the hub, connecting again whenever it goes away, and carries out what it asks.

	A hub that speaks another version of the protocol is told once to `on_outdated`,
	and tried again at the slowest pace, as the one that is behind may be updated meanwhile. """
	from websockets.asyncio.client import connect

	failures, outdated = 0, False
	while True:
		try:
			async with connect(
				url, additional_headers={"Authorization": f"Bearer {token}"}, subprotocols=[Subprotocol(SUBPROTOCOL)], max_size=None,
			) as socket:
				if socket.subprotocol == SUBPROTOCOL:
					LOG.warning("Connected to the hub as %s", runner.machine)
					failures, outdated = 0, False
					runner.socket = socket
					await runner.connected()
					async for message in socket:
						await carry_out(runner, socket, message)
				else:
					failures = len(RETRY_S)
					if not outdated:
						outdated = True
						reason = await refusal(socket)
						LOG.error("The hub and %s speak other protocols, update the one behind: %s", runner.machine, reason)
						on_outdated()
		except (OSError, WebSocketException) as error:
			LOG.warning("Hub unreachable (%s)", error)
		except Exception:
			LOG.exception("The connection to the hub failed")
		runner.socket = None
		await asyncio.sleep(RETRY_S[min(failures, len(RETRY_S) - 1)])
		failures += 1


async def refusal(socket: ClientConnection) -> str:
	""" What the hub says as it closes on a version it does not speak, which a hub of another version may not say at all. """
	with contextlib.suppress(TimeoutError):
		await asyncio.wait_for(socket.wait_closed(), REASON_WAIT_S)
	return socket.close_reason or f"it does not accept {SUBPROTOCOL}"


async def carry_out(runner: Handler, socket: Socket, line: str | bytes) -> None:
	""" Carries out a message of the hub: what goes wrong ends that conversation's turn as failed, never the runner,
	only a lost connection reaching `serve`. """
	try:
		message = to_runner.DECODER.decode(line)
	except msgspec.DecodeError as error:
		LOG.warning("Dropped a message from the hub: %s", error)
		return
	try:
		# Sent from here for every machine, whose own handling never sees it
		if isinstance(message, to_runner.Video):
			videos.send_soon(message, socket)
		else:
			await runner.handle(message)
	except Exception as error:
		LOG.exception("Could not carry out the hub's %s", type(message).__name__)
		match message:
			case to_runner.About(conversation=conversation) if conversation:
				text = f"The runner failed: {str(error) or type(error).__name__}"
				failed = to_hub.Event(conversation=conversation, event=to_hub.Failed(text=text))
				await socket.send(to_hub.ENCODER.encode(failed).decode())
			case _:
				pass

