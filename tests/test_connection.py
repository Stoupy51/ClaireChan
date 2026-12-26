""" The connection of a runner to the hub, which stays open whatever goes wrong as it opens. """
# Imports
import asyncio
import contextlib

import pytest
from waiting import eventually_async
from websockets.asyncio import server as websocket_server
from websockets.typing import Subprotocol

from clairechan.hub_protocol import SUBPROTOCOL, connection, to_runner
from clairechan.hub_protocol.connection import Socket


# Classes
class Waiting:
	""" A runner that counts the times the hub opened a connection to it. """
	machine = "pc"

	def __init__(self) -> None:
		self.socket: Socket | None = None
		self.loop = None
		self.opened = 0

	async def handle(self, message: to_runner.Message) -> None:
		return None

	async def connected(self) -> None:
		self.opened += 1


# Functions
def test_a_runner_refused_for_its_version_says_so_once_and_tries_again_at_its_slowest_pace(
	monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	monkeypatch.setattr(connection, "RETRY_S", (0.01, 0.3))
	reason = "The hub speaks clairechan.2, not clairechan.1"
	attempts: list[int] = []
	told: list[str] = []

	async def refuse(socket: websocket_server.ServerConnection) -> None:
		attempts.append(1)
		await socket.close(4426, reason)

	async def scenario() -> Waiting:
		runner = Waiting()
		async with websocket_server.serve(refuse, "127.0.0.1", 0) as hub:
			url = f"ws://127.0.0.1:{hub.sockets[0].getsockname()[1]}"
			with contextlib.suppress(TimeoutError):
				async with asyncio.timeout(1.5):
					await connection.serve(runner, url, "token", lambda: told.append("outdated"))
		return runner

	runner = asyncio.run(scenario())
	assert (told, runner.opened) == (["outdated"], 0)
	assert 2 <= len(attempts) <= 8
	assert (caplog.text.count("speak other protocols"), caplog.text.count(reason)) == (1, 1)


def test_a_runner_that_fails_as_a_connection_opens_connects_again(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(connection, "RETRY_S", (0.01,))

	class Failing(Waiting):
		async def connected(self) -> None:
			await super().connected()
			if self.opened == 1:
				raise ValueError("a copy that cannot be read")

	async def welcome(socket: websocket_server.ServerConnection) -> None:
		await socket.wait_closed()

	async def scenario() -> None:
		runner = Failing()
		async with websocket_server.serve(welcome, "127.0.0.1", 0, subprotocols=[Subprotocol(SUBPROTOCOL)]) as hub:
			url = f"ws://127.0.0.1:{hub.sockets[0].getsockname()[1]}"
			serving = asyncio.create_task(connection.serve(runner, url, "token"))
			await eventually_async(lambda: runner.opened == 2, "a second connection")
			serving.cancel()

	asyncio.run(scenario())

