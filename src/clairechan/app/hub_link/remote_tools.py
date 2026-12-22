""" The PC's actions as the conversations of the other machines call them through the hub: the same as for her own sessions, within the
tool matrix and what the config lets her do in each application, and asking the user first where hers do. """
# Imports
import json
import threading
from collections.abc import Callable

import msgspec

from clairechan.app.sessions.mcp_server import ActionServer, error
from clairechan.claude_code import hooks
from clairechan.conversations.copies import Rules
from clairechan.hub_protocol import to_hub, to_runner


# Classes
class RemoteTools:
	""" Answers the calls the hub hands the PC, each on a thread of its own, as an action may take a minute. """

	def __init__(
		self, tools: ActionServer, ask_first: Callable[[str, dict[str, object]], str | None], rules: Rules,
		send: Callable[[to_hub.Frame], None],
	) -> None:
		""" `ask_first` and `send` are called from those threads. """
		self.tools, self.ask_first, self.rules, self.send = tools, ask_first, rules, send

	def offered(self) -> list[dict[str, object]]:
		""" The tools the other machines may call, without those that keep a conversation on the PC once it used them. """
		return [
			tool for tool in self.tools.tools.get("remote", [])
			if not self.rules.refusal((), f'"name":"mcp__clairechan__{tool["name"]}"'.encode())
		]

	def answer(self, message: to_runner.McpCall) -> None:
		def reply() -> None:
			answer = self.hook_reply(message.request) if message.server == "ask_first" else self.result(message.request)
			self.send(to_runner.McpAnswer(call=message.call, answer=msgspec.Raw(answer), runner=message.runner))

		threading.Thread(target=reply, daemon=True, name="remote tool").start()

	def hook_reply(self, payload: msgspec.Raw) -> bytes:
		""" Has the session ask the user, on the device they use, before it acts in one of their applications. """
		event = msgspec.json.decode(payload, type=hooks.PreToolUse)
		reason = self.ask_first(event.tool_name, event.tool_input)
		return hooks.tool_decision("ask", reason) if reason else b"null"

	def result(self, body: msgspec.Raw) -> bytes:
		request = json.loads(bytes(body))
		name = request["params"]["name"]
		if any(tool["name"] == name for tool in self.offered()):
			return json.dumps(self.tools.answer(request, "remote")).encode()
		return json.dumps(error(request, -32602, f"The PC does not let other machines call {name}")).encode()

