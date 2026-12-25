""" The local endpoint the sessions' hooks post to. """
# Imports
import logging
import re
import threading
import urllib.parse
from collections.abc import Callable
from email.message import Message
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import override

import msgspec
import stouputils as stp
from PySide6.QtCore import QObject, Signal, SignalInstance
from stouputils.typing import JsonDict

from clairechan.app.sessions.notes import Notes, Turn
from clairechan.app.sessions.session import Session
from clairechan.claude_code import hooks

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Classes
@stp.inheritable
class HookServer(QObject):
	""" Local endpoint for the sessions' `type: "http"` hooks, relaying each payload to the Qt thread with the conversation's id,
	the last part of the address its session posts to. """
	received = Signal(str, object)
	""" Each hook as it comes, after the `Turn` its prompt starts. """
	posted = Signal(str, object)
	""" The hooks and, among them, the notes to the user that Claude Code posts none for. """
	thought = Signal(str, object)
	""" Each `Thought` of a turn, in order with its hooks. """
	assistant: str = ""
	""" The voice can move to another conversation while a tool is running. """

	def __init__(self, ask_first: Callable[[str, JsonDict], str | None], engine: type[Session]) -> None:
		""" Starts the endpoint.

		Args:
			ask_first: Why the session must ask the user before a tool call, from its name and input, None when it need not.
			engine: The sessions' engine, which answers the hooks that wait for the user.
		"""
		super().__init__()
		self.notes = Notes(self.received)
		self.notes.posted.connect(self.posted)
		self.notes.thought.connect(self.thought)
		hooks_server = self

		class Handler(BaseHTTPRequestHandler):
			def do_POST(self) -> None:
				if not is_local_request(self.headers):
					self.send_error(403)
					return
				payload = self.rfile.read(int(self.headers["Content-Length"]))
				conversation = urllib.parse.urlsplit(self.path).path.strip("/")
				body = reply(hooks_server.received, conversation, payload, ask_first, engine)
				self.send_response(200)
				self.send_header("Content-Length", str(len(body)))
				self.end_headers()
				self.wfile.write(body)

			@override
			def log_message(self, format: str, *args: object) -> None:
				pass

		server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
		self.url = f"http://127.0.0.1:{server.server_port}"
		threading.Thread(target=server.serve_forever, daemon=True).start()



# Functions
def reply(
	relay: SignalInstance, conversation_id: str, payload: bytes,
	ask_first: Callable[[str, JsonDict], str | None], engine: type[Session],
) -> bytes:
	""" Relays a hook's event to the Qt thread, and returns what the hook gets back: nothing for a payload the app does not follow,
	which is logged, as Claude Code must never see a hook fail because the app reads it more strictly. """
	hooks.record(payload)
	try:
		event = hooks.decode(payload)
	except msgspec.DecodeError as error:
		LOG.warning("Dropped a %s hook: %s", hooks.name_of(payload) or "?", error)
		return b""

	if (waited := engine.wait(relay, conversation_id, event)) is not None:
		return waited
	if isinstance(event, hooks.UserPromptSubmit):
		relay.emit(conversation_id, Turn(event))
	relay.emit(conversation_id, event)
	match event:
		case hooks.PreToolUse(tool_name=tool, tool_input=tool_input) if reason := ask_first(tool, tool_input):
			return hooks.tool_decision("ask", reason)
		case _:
			# Only a tool call can be asked about first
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

