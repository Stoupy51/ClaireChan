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

from clairechan.app.sessions.prompt import HAND_OFF_AFTER, HAND_OFF_REFUSAL
from clairechan.app.sessions.session import Session
from clairechan.claude_code import hooks

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
LONG_WORK: frozenset[str] = frozenset({"Edit", "Write", "NotebookEdit", "Bash", "PowerShell"})
""" Tools the assistant hands off past `HAND_OFF_AFTER` calls in a turn. """


# Classes
class TurnTools:
	""" The tool calls each conversation made in its running turn, counted from the threads the hook server answers on.
	Its agents' calls are not counted: a background agent does long work by design. """

	def __init__(self) -> None:
		self.lock = threading.Lock()
		self.counts: dict[str, int] = {}

	def refuses(self, conversation_id: str, event: hooks.Event) -> bool:
		""" Counts the event, and says whether it is a file edit or a command past `HAND_OFF_AFTER` tool calls of its turn. """
		match event:
			case hooks.UserPromptSubmit():
				with self.lock:
					self.counts[conversation_id] = 0
				return False
			case hooks.PreToolUse(agent_id="", tool_name=tool):
				with self.lock:
					count = self.counts[conversation_id] = self.counts.get(conversation_id, 0) + 1
				return tool in LONG_WORK and count > HAND_OFF_AFTER
			case _:
				return False


@stp.inheritable
class HookServer(QObject):
	""" Local endpoint for the sessions' `type: "http"` hooks, relaying each payload to the Qt thread with the conversation's id,
	the last part of the address its session posts to. """
	posted = Signal(str, object)
	assistant: str = ""
	""" The voice can move to another conversation while a tool is running. """

	def __init__(self, ask_first: Callable[[str, JsonDict], str | None], engine: type[Session]) -> None:
		""" Starts the endpoint.

		Args:
			ask_first: Why the session must ask the user before a tool call, from its name and input, None when it need not.
			engine: The sessions' engine, which answers the hooks that wait for the user.
		"""
		super().__init__()
		hooks_server = self
		turn_tools = TurnTools()

		class Handler(BaseHTTPRequestHandler):
			def do_POST(self) -> None:
				if not is_local_request(self.headers):
					self.send_error(403)
					return
				payload = self.rfile.read(int(self.headers["Content-Length"]))
				conversation = urllib.parse.urlsplit(self.path).path.strip("/")
				counted = turn_tools if conversation == hooks_server.assistant else None
				body = reply(hooks_server.posted, conversation, payload, ask_first, engine, counted)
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
	ask_first: Callable[[str, JsonDict], str | None], engine: type[Session], turn_tools: TurnTools | None,
) -> bytes:
	""" Relays a hook's event to the Qt thread, and returns what the hook gets back: nothing for a payload the app does not follow,
	which is logged, as Claude Code must never see a hook fail because the app reads it more strictly.

	Args:
		turn_tools: What refuses the edits of a long turn, None for a conversation whose edits are never refused.
	"""
	hooks.record(payload)
	try:
		event = hooks.decode(payload)
	except msgspec.DecodeError as error:
		LOG.warning("Dropped a %s hook: %s", hooks.name_of(payload) or "?", error)
		return b""

	if (waited := engine.wait(relay, conversation_id, event)) is not None:
		return waited
	relay.emit(conversation_id, event)
	if turn_tools and turn_tools.refuses(conversation_id, event):
		return hooks.tool_decision("deny", HAND_OFF_REFUSAL)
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

