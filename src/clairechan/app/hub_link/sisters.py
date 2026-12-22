""" What the hub is told of a sister session of the PC, and asks of it: a window to compact at, and what fills its context. """
# Imports
from collections.abc import Callable, Iterable

import msgspec

from clairechan.app.sessions.remote.measure import measure_copy
from clairechan.claude_code import background
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import steps, to_hub, to_runner
from clairechan.link import PEER, to_face

# Constants
CHILD_PREFIX: str = "child-"
""" Put before the id `claude --bg` gives a child session to make its conversation's id on the hub. """
STEPS_BYTES: int = 4_000_000
""" The most a message's steps take, unless one alone is larger. The hub hangs up on a message over its `MESSAGE_BYTES`. """


# Classes
class Teller:
	""" Tells the hub the steps of the sister sessions that it does not keep yet. """

	def __init__(self, send: Callable[[to_hub.Child], None]) -> None:
		self.send = send
		self.kept: dict[str, list[str]] = {}
		""" The digests of the steps the hub keeps of each conversation, as it told them, then as they are sent. """

	def on_held(self, kept: dict[str, list[str]], children: Iterable[to_hub.Child]) -> None:
		""" Takes what the hub keeps, told each time the connection opens, and sends it what it missed. """
		self.kept = kept
		for child in children:
			self.tell(child)

	def tell(self, child: to_hub.Child) -> None:
		""" Sends the state of a session, given with all of its steps, and those the hub lacks.
		Their screenshots may fill several messages, each following the one before. """
		told = steps.digests(child.events)
		first = steps.shared(told, self.kept.get(child.conversation, []))
		if first < len(told):
			self.kept[child.conversation] = told

		size = 0
		for number in range(first, len(told)):
			length = len(to_hub.ENCODER.encode(child.events[number]))
			if number > first and size + length > STEPS_BYTES:
				self.send(msgspec.structs.replace(child, start=first, events=child.events[first:number]))
				first, size = number, 0
			size += length
		self.send(msgspec.structs.replace(child, start=first, events=child.events[first:]))


# Functions
def resize(message: to_runner.Model) -> None:
	""" A sister session takes the window alone of the choice the hub sends, by restarting. """
	if message.autocompact and message.conversation.startswith(CHILD_PREFIX):
		PEER.send(to_face.ResizeChild(id=message.conversation.removeprefix(CHILD_PREFIX), window=message.autocompact))


def measure(child: to_hub.Child, env: dict[str, str], tell: Callable[[to_hub.Context], None]) -> None:
	# The copy takes none of the child's settings by itself, its window among them
	settings = background.settings_of(child.conversation.removeprefix(CHILD_PREFIX), env)
	options = ["--settings", settings] if settings else []
	measure_copy(child.session, folder_of(child.cwd), env, tell, options)

