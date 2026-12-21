""" The hub's MCP tools for the sessions of a machine connected to the hub: a server on this machine's loopback relays each request
over the machine's own connection to the hub, so that a session needs no token and no certificate of its own. """
# Imports
import asyncio
import json
import uuid
from http.server import BaseHTTPRequestHandler
from typing import override

import msgspec

from clairechan import loopback
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import Handler

# Constants
CALL_TIMEOUT_S: float = 60.0
""" How long a request waits for the hub's answer. """


# Classes
class Relay:
	""" Serves the hub's tools at an address of this machine that no other program knows, on threads of its own. """

	def __init__(self, handler: Handler, kept: str = "") -> None:
		""" `kept` names the address a later start serves again, for the sessions that outlive their host. """
		self.handler = handler
		self.waiting: dict[str, asyncio.Future[msgspec.Raw]] = {}
		""" The requests sent to the hub, by the `call` its answer names, kept on the handler's loop. """
		address, relay = loopback.kept(kept), self

		class Request(BaseHTTPRequestHandler):
			def do_POST(self) -> None:
				if self.path.strip("/") != address.token:
					self.send_error(403)
					return
				try:
					request = msgspec.json.decode(self.rfile.read(int(self.headers["Content-Length"])), type=msgspec.Raw)
					answer = relay.relay(request)
				except msgspec.DecodeError:
					self.send_error(400, "Not JSON")
					return
				except (ConnectionError, TimeoutError) as error:
					self.send_error(503, str(error) or "The hub did not answer")
					return
				body = bytes(answer) if bytes(answer) != b"null" else b""
				self.send_response(200 if body else 202)
				self.send_header("Content-Type", "application/json")
				self.send_header("Content-Length", str(len(body)))
				self.end_headers()
				self.wfile.write(body)

			@override
			def log_message(self, format: str, *args: object) -> None:
				pass

		self.server = loopback.serve(Request, address, kept)
		url = f"http://127.0.0.1:{self.server.server_port}/{address.token}"
		self.servers = {"maps": {"type": "http", "url": url}}
		""" The MCP servers a session takes in its `--mcp-config`, whose tools its `--allowedTools` allows as `mcp__<name>`. """

	def options(self) -> list[str]:
		""" The options of `claude` that give a session the hub's tools. """
		allowed = ",".join(f"mcp__{name}" for name in self.servers)
		return ["--mcp-config", json.dumps({"mcpServers": self.servers}), "--allowedTools", allowed]

	def relay(self, request: msgspec.Raw) -> msgspec.Raw:
		""" The hub's answer to a JSON-RPC request, `null` for a notification.

		Raises:
			ConnectionError: The hub is out of reach.
			TimeoutError: The hub did not answer in `CALL_TIMEOUT_S`.
		"""
		if not (loop := self.handler.loop):
			raise ConnectionError("The hub is out of reach")
		return asyncio.run_coroutine_threadsafe(self.ask(request), loop).result(CALL_TIMEOUT_S)

	async def ask(self, request: msgspec.Raw) -> msgspec.Raw:
		if not (socket := self.handler.socket):
			raise ConnectionError("The hub is out of reach")
		call = uuid.uuid4().hex
		self.waiting[call] = answer = asyncio.get_running_loop().create_future()
		try:
			await socket.send(to_hub.ENCODER.encode(to_hub.Mcp(call=call, request=request)).decode())
			return await asyncio.wait_for(answer, CALL_TIMEOUT_S)
		finally:
			del self.waiting[call]

	def answered(self, message: to_runner.McpAnswer) -> None:
		""" Takes the hub's answer, on the handler's loop, unless its request stopped waiting. """
		if answer := self.waiting.get(message.call):
			answer.set_result(message.answer)

