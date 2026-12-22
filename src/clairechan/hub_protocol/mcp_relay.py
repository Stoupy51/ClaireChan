""" The MCP servers the hub gives the sessions of a machine: a server on this machine's loopback relays each request
over the machine's own connection to the hub, so that a session needs no token and no certificate of its own.

The hub answers for its mind maps, and has the PC answer for its actions, which the sessions of any other machine take.
A hook has the PC asked first whether a call that acts in one of its applications needs the user's permission.
"""
# Imports
import asyncio
import json
import uuid
from http.server import BaseHTTPRequestHandler
from typing import override

import msgspec
from websockets.exceptions import WebSocketException

from clairechan import loopback
from clairechan.claude_code import hooks
from clairechan.conversations.permission import ACTING_TOOLS
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import Handler

# Constants
CALL_TIMEOUT_S: float = 100.0
""" How long a request waits for its answer, longer than the PC gives the slowest of its actions. """
HOOK_TIMEOUT_S: float = CALL_TIMEOUT_S + 20.0
""" How long Claude Code waits for the hook, which always answers sooner: it lets the call through once it stops waiting. """
PATHS: dict[str, to_runner.McpServer] = {"": "maps", "clairechan": "clairechan", "ask_first": "ask_first"}
""" What a request is for, by the end of the address it is posted to. """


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
				token, _, path = self.path.strip("/").partition("/")
				if token != address.token or not (server := PATHS.get(path)):
					self.send_error(403)
					return
				try:
					request = msgspec.json.decode(self.rfile.read(int(self.headers["Content-Length"])), type=msgspec.Raw)
					answer = relay.relay(server, request)
				except msgspec.DecodeError:
					self.send_error(400, "Not JSON")
					return
				except (ConnectionError, TimeoutError, WebSocketException) as error:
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
		self.url = f"http://127.0.0.1:{self.server.server_port}/{address.token}"
		self.servers = {"maps": {"type": "http", "url": self.url}}
		""" The MCP servers a session takes in its `--mcp-config`, whose tools its `--allowedTools` allows as `mcp__<name>`. """
		# The PC's own sessions reach its actions without the hub
		if handler.machine != "pc":
			self.servers["clairechan"] = {"type": "http", "url": f"{self.url}/clairechan"}

	def options(self) -> list[str]:
		""" The options of `claude` that give a session of another machine than the PC the hub's tools. """
		allowed = ",".join(f"mcp__{name}" for name in self.servers)
		hook = {"type": "http", "url": f"{self.url}/ask_first", "timeout": HOOK_TIMEOUT_S}
		settings = {"hooks": {"PreToolUse": [{"matcher": "|".join(ACTING_TOOLS), "hooks": [hook]}]}}
		return [
			"--mcp-config", json.dumps({"mcpServers": self.servers}), "--allowedTools", allowed, "--settings", json.dumps(settings),
		]

	def relay(self, server: to_runner.McpServer, request: msgspec.Raw) -> msgspec.Raw:
		""" The answer to a request, `null` for a JSON-RPC notification or a hook that lets the call through.

		Raises:
			ConnectionError: The hub is out of reach.
			TimeoutError: No answer came in `CALL_TIMEOUT_S`.
		"""
		try:
			if not (loop := self.handler.loop):
				raise ConnectionError("The hub is out of reach")
			return asyncio.run_coroutine_threadsafe(self.ask(server, request), loop).result(CALL_TIMEOUT_S)
		except (ConnectionError, TimeoutError, WebSocketException):
			if server != "ask_first":
				raise
			# Claude Code runs the tool when its hook fails, so an unanswered one refuses it
			return msgspec.Raw(hooks.tool_decision("deny", "The PC did not say whether this needs the user's permission."))

	async def ask(self, server: to_runner.McpServer, request: msgspec.Raw) -> msgspec.Raw:
		if not (socket := self.handler.socket):
			raise ConnectionError("The hub is out of reach")
		call = uuid.uuid4().hex
		self.waiting[call] = answer = asyncio.get_running_loop().create_future()
		try:
			await socket.send(to_hub.ENCODER.encode(to_hub.Mcp(call=call, request=request, server=server)).decode())
			return await asyncio.wait_for(answer, CALL_TIMEOUT_S)
		finally:
			del self.waiting[call]

	def answered(self, message: to_runner.McpAnswer) -> None:
		""" Takes the hub's answer, on the handler's loop, unless its request stopped waiting. """
		if answer := self.waiting.get(message.call):
			answer.set_result(message.answer)

