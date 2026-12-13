""" The MCP server of the hidden session and of its child sessions, relaying their tool calls to the process holding the actions. """
# Imports
import json
import queue
import secrets
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BufferedIOBase
from typing import override

import stouputils as stp
from stouputils.typing import JsonDict

from clairechan.app.sessions.hook_server import is_local_request
from clairechan.app.sessions.sisters import Sisters
from clairechan.link import Link, to_face

# Constants
CALL_TIMEOUT_S: float = 90.0
""" How long a tool call waits for its answer, longer than the slowest action takes. """
TOOLS_WAIT_S: float = 30.0
""" How long a session listing its tools waits for the process that holds the actions to have given them. """
KEEPALIVE_S: float = 15.0
""" How long a stream to a session stays silent before a comment line shows it is still open. """


# Classes
@stp.inheritable
class ActionServer:
	""" Serves each role its tools at an address no other program knows, and relays its calls over the link. """

	def __init__(self, link: Link) -> None:
		self.link = link
		self.sisters: Sisters | None = None
		self.parents: dict[str, str] = {}
		self.compactions: set[str] = set()
		self.tools: dict[str, list[JsonDict]] = {}
		""" The tools of each role: "main" for the hidden session, "child" for the sessions it starts. """
		self.streams: list[tuple[str, queue.Queue[JsonDict]]] = []
		""" The streams the sessions keep open to be told their tools changed. """
		self.offered = threading.Event()
		roles = {secrets.token_urlsafe(16): "main", secrets.token_urlsafe(16): "child"}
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

		server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.urls = {role: f"http://127.0.0.1:{server.server_port}/{token}" for token, role in roles.items()}
		""" The address of each role. """
		threading.Thread(target=server.serve_forever, daemon=True).start()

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
				if params["name"] == "compact" and parent:
					self.compactions.add(parent)
					result = {"content": [{"type": "text", "text": "Compaction queued after this reply."}], "isError": False}
				elif params["name"] == "child_session" and self.sisters:
					try:
						result = self.start_sister(self.sisters, params.get("arguments", {}), parent if role == "main" else "")
					except (TimeoutError, ValueError, OSError) as exc:
						return error(request, -32602, str(exc) or "The PC did not start the session")
				else:
					result = self.call(params)
			case "tools/call":
				return error(request, -32602, f"Unknown tool {request['params']['name']}")
			case "ping":
				result = {}
			case method:
				return error(request, -32601, f"Unknown method {method}")
		return {"jsonrpc": "2.0", "id": request["id"], "result": result}

	def start_sister(self, sisters: Sisters, arguments: dict[str, object], parent: str) -> dict[str, object]:
		args = sisters.resolve(arguments)
		if args["engine"] == "claude":
			return self.call({"name": "child_session", "arguments": args})
		if not parent:
			raise ValueError("Codex needs a parent session on the PC")
		text = sisters.request_sister(parent, args)
		return {"content": [{"type": "text", "text": text}], "isError": False}

	def call(self, params: JsonDict) -> JsonDict:
		""" What the action answers, as the process that holds it writes it: its `content`, and `isError`. """
		try:
			reply = self.link.ask(to_face.Tool(name=params["name"], arguments=params.get("arguments", {}))).result(CALL_TIMEOUT_S)
		except (TimeoutError, ConnectionError):
			return {"content": [{"type": "text", "text": f"{params['name']} did not answer"}], "isError": True}
		return {"content": reply.content, "isError": reply.is_error}


# Functions
def error(request: JsonDict, code: int, message: str) -> JsonDict:
	return {"jsonrpc": "2.0", "id": request["id"], "error": {"code": code, "message": message}}

