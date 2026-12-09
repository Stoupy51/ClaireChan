""" The local endpoint the sessions' hooks post to. """
# Imports
import json
import re
import threading
from collections.abc import Callable
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, override

import stouputils as stp
from PySide6.QtCore import QObject, Signal, SignalInstance
from stouputils.typing import JsonDict

from clairechan.app.sessions.session import Session


# Classes
@stp.inheritable
class HookServer(QObject):
	""" Local endpoint for the sessions' `type: "http"` hooks, relaying each payload to the Qt thread with the conversation's id,
	the last part of the address its session posts to. """
	posted = Signal(str, dict)

	def __init__(self, ask_first: Callable[[str, JsonDict], str | None], engine: type[Session]) -> None:
		""" Starts the endpoint.

		Args:
			ask_first: Why the session must ask the user before a tool call, from its name and input, None when it need not.
			engine: The sessions' engine, which answers the hooks that wait for the user.
		"""
		super().__init__()
		relay = self.posted

		class Handler(BaseHTTPRequestHandler):
			def do_POST(self) -> None:
				if not is_local_request(self.headers):
					self.send_error(403)
					return
				event = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
				body = reply(relay, self.path.strip("/"), event, ask_first, engine)
				self.send_response(200)
				self.send_header("Content-Length", str(len(body)))
				self.end_headers()
				self.wfile.write(body)

			@override
			def log_message(self, format: str, *args: Any) -> None:
				pass

		server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.url = f"http://127.0.0.1:{server.server_port}"
		threading.Thread(target=server.serve_forever, daemon=True).start()



# Functions
def reply(
	relay: SignalInstance, conversation_id: str, event: JsonDict,
	ask_first: Callable[[str, JsonDict], str | None], engine: type[Session],
) -> bytes:
	""" Relays a hook's event to the Qt thread, and returns what the hook gets back. """
	if (waited := engine.wait(relay, conversation_id, event)) is not None:
		return waited
	relay.emit(conversation_id, event)
	if event["hook_event_name"] == "PreToolUse" and (reason := ask_first(event["tool_name"], event["tool_input"])):
		decision = {"hookEventName": "PreToolUse", "permissionDecision": "ask", "permissionDecisionReason": reason}
		return json.dumps({"hookSpecificOutput": decision}).encode()
	return b""


def is_local_request(headers: Message) -> bool:
	""" Whether a request comes from a program of this computer, not a web page (`Origin`, rebound `Host`).

	>>> request = Message()
	>>> request["Host"] = "127.0.0.1:50000"
	>>> is_local_request(request)
	True
	>>> request["Origin"] = "https://example.com"
	>>> is_local_request(request)
	False
	>>> del request["Origin"]
	>>> request.replace_header("Host", "example.com:50000")
	>>> is_local_request(request)
	False
	"""
	return "Origin" not in headers and re.fullmatch(r"127\.0\.0\.1:\d+", headers.get("Host", "")) is not None

