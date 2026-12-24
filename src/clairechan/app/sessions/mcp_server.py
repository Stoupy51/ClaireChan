""" The MCP server of the hidden session and of its child sessions, relaying their tool calls to the process holding the actions. """
# Imports
import json
import queue
import secrets
import threading
from concurrent.futures import Future
from http.server import BaseHTTPRequestHandler
from io import BufferedIOBase
from typing import TYPE_CHECKING, override

import stouputils as stp
from PySide6.QtCore import QObject, Signal
from stouputils.typing import JsonDict

from clairechan import loopback
from clairechan.app import loop
from clairechan.app.sessions import desktop
from clairechan.app.sessions.hook_server import is_local_request
from clairechan.engines.codex_process import CodexProcess
from clairechan.link import Link, to_face

if TYPE_CHECKING:
	from clairechan.app.core import Core

# Constants
CALL_TIMEOUT_S: float = 90.0
""" How long a tool call waits for its answer, longer than the slowest action takes. """
TOOLS_WAIT_S: float = 30.0
""" How long a session listing its tools waits for the process that holds the actions to have given them. """
KEEPALIVE_S: float = 15.0
""" How long a stream to a session stays silent before a comment line shows it is still open. """


# Classes
@stp.inheritable
class ActionServer(QObject):
	""" Serves each role its tools at an address no other program knows, and relays its calls over the link. """

	requested = Signal(str, str, object, object)

	def __init__(self, link: Link) -> None:
		super().__init__()
		self.link = link
		self.core: Core | None = None
		self.requested.connect(self.on_request)
		self.parents: dict[str, str] = {}
		self.compactions: set[str] = set()
		self.tools: dict[str, list[JsonDict]] = {}
		""" The tools of each role: "main" for the hidden session, "child" for the sessions it starts. """
		self.streams: list[tuple[str, queue.Queue[JsonDict]]] = []
		""" The streams the sessions keep open to be told their tools changed. """
		self.offered = threading.Event()
		# Her sister sessions outlive the app, which serves them again at the address of its last start
		child = loopback.kept("tools")
		roles = {secrets.token_urlsafe(16): "main", child.token: "child"}
		answer, stream, parents = self.answer, self.stream, self.parents

		class Handler(BaseHTTPRequestHandler):
			def do_POST(self) -> None:
				token = self.path.strip("/")
				role = "main" if token in parents else roles.get(token)
				if not role or not is_local_request(self.headers):
					self.send_error(403)
					return
				response = answer(json.loads(self.rfile.read(int(self.headers["Content-Length"]))), role, parents.get(token, ""))
				body = b"" if response is None else json.dumps(response).encode()
				self.send_response(202 if response is None else 200)
				self.send_header("Content-Type", "application/json")
				self.send_header("Content-Length", str(len(body)))
				self.end_headers()
				self.wfile.write(body)

			def do_GET(self) -> None:
				token = self.path.strip("/")
				role = "main" if token in parents else roles.get(token)
				if not role or not is_local_request(self.headers):
					self.send_error(403)
					return
				self.send_response(200)
				self.send_header("Content-Type", "text/event-stream")
				self.end_headers()
				stream(role, self.wfile)

			@override
			def log_message(self, format: str, *args: object) -> None:
				pass

		self.server = loopback.serve(Handler, child, "tools")
		self.urls = {role: f"http://127.0.0.1:{self.server.server_port}/{token}" for token, role in roles.items()}
		""" The address of each role. """

	def for_session(self, conversation: str) -> str:
		""" Bind callbacks to the originating conversation, even if the user focuses another one. """
		token = secrets.token_urlsafe(24)
		self.parents[token] = conversation
		return self.urls["main"].rsplit("/", 1)[0] + "/" + token

	def revoke(self, conversation: str) -> None:
		self.compactions.discard(conversation)
		for token, name in list(self.parents.items()):
			if name == conversation:
				del self.parents[token]

	def offer(self, tools: dict[str, list[JsonDict]]) -> list[str]:
		""" Takes the tools of each role and tells the sessions holding a stream that theirs changed.

		Returns the roles with no stream, which have to be started again to read them.
		"""
		changed = [role for role in tools if self.offered.is_set() and tools[role] != self.tools.get(role)]
		self.tools = tools
		self.offered.set()
		streams = list(self.streams)
		listening = {role for role, _stream in streams}
		for role, messages in streams:
			if role in changed:
				messages.put({"jsonrpc": "2.0", "method": "notifications/tools/list_changed"})
		return [role for role in changed if role not in listening]

	def stream(self, role: str, out: BufferedIOBase) -> None:
		""" Writes what is to tell a session until it closes its end. """
		messages: queue.Queue[JsonDict] = queue.Queue()
		self.streams.append((role, messages))
		try:
			while True:
				try:
					out.write(f"event: message\ndata: {json.dumps(messages.get(timeout=KEEPALIVE_S))}\n\n".encode())
				except queue.Empty:
					out.write(b": keepalive\n\n")
				out.flush()
		except OSError:
			self.streams.remove((role, messages))

	def answer(self, request: JsonDict, role: str, parent: str = "") -> JsonDict | None:
		""" The JSON-RPC response to a request, None for a notification. """
		if "id" not in request:
			return None

		result: JsonDict
		match request["method"]:
			case "initialize":
				result = {
					"protocolVersion": request["params"]["protocolVersion"],
					"capabilities": {"tools": {"listChanged": True}},
					"serverInfo": {"name": "clairechan", "version": "1"},
				}
			case "tools/list":
				self.offered.wait(TOOLS_WAIT_S)
				result = {"tools": self.tools.get(role, [])}
			case "tools/call" if any(tool["name"] == request["params"]["name"] for tool in self.tools.get(role, [])):
				params = request["params"]
				try:
					result = self.dispatch(params["name"], params.get("arguments", {}), parent)
				except (TimeoutError, ValueError, OSError) as exc:
					return error(request, -32602, str(exc) or "The session did not answer")
			case "tools/call":
				return error(request, -32602, f"Unknown tool {request['params']['name']}")
			case "ping":
				result = {}
			case method:
				return error(request, -32601, f"Unknown method {method}")
		return {"jsonrpc": "2.0", "id": request["id"], "result": result}

	def dispatch(self, name: str, args: dict[str, object], parent: str) -> dict[str, object]:
		if name == "compact" and parent:
			self.compactions.add(parent)
			return text_result("Compaction queued after this reply.")
		if not self.core:
			return self.call(name, args)

		if name == "child_session":
			args = self.core.sisters.resolve(args)
			if args["engine"] == "codex" and not parent:
				raise ValueError("Only a conversation of the user on the PC starts a Codex sister session")
		of_session = ("child_session", "dream", "model", "stop_all", "context", "plan_usage", "agent_progress")
		if name not in (of_session if parent else ("child_session",)):
			return self.call(name, args)

		result: Future[str | CodexProcess | None] = Future()
		self.requested.emit(parent, name, args, result)
		answer = result.result(30)
		if isinstance(answer, CodexProcess):
			answer = loop.submit(answer.usage_report(name)).result(CALL_TIMEOUT_S)
		return text_result(answer) if answer is not None else self.call(name, args)

	def on_request(self, parent: str, name: str, args: dict[str, object], result: Future[str | CodexProcess | None]) -> None:
		try:
			if self.core and not parent:
				# A sister session starts another: waking on its end would wake the user's assistant instead of the caller
				args.update(account=self.core.pool.for_sister(self.core.registry.current().account).name, wake="false")
				result.set_result(None)
				return
			if not self.core or not (session := self.core.sessions.get(parent)):
				raise ValueError("The calling session has ended")
			result.set_result(desktop.session_tool(self.core, session, name, args))
		except (OSError, ValueError, RuntimeError) as error:
			result.set_exception(ValueError(str(error)))

	def call(self, name: str, args: dict[str, object]) -> dict[str, object]:
		""" What the action answers, as the process that holds it writes it: its `content`, and `isError`. """
		try:
			reply = self.link.ask(to_face.Tool(name=name, arguments=args)).result(CALL_TIMEOUT_S)
		except (TimeoutError, ConnectionError):
			return {"content": [{"type": "text", "text": f"{name} did not answer"}], "isError": True}
		return {"content": reply.content, "isError": reply.is_error}


# Functions
def text_result(text: str) -> dict[str, object]:
	return {"content": [{"type": "text", "text": text}], "isError": False}


def error(request: JsonDict, code: int, message: str) -> JsonDict:
	return {"jsonrpc": "2.0", "id": request["id"], "error": {"code": code, "message": message}}

