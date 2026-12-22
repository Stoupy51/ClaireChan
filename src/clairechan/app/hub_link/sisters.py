""" What the hub asks of a sister session of the PC: a window to compact at, and what fills its context. """
# Imports
from collections.abc import Callable

from clairechan.app.sessions.remote.measure import measure_copy
from clairechan.claude_code import background
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.link import PEER, to_face

# Constants
CHILD_PREFIX: str = "child-"
""" Put before the id `claude --bg` gives a child session to make its conversation's id on the hub. """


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

