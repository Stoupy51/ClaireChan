""" What an action is, apart from the actions themselves, so that a group of actions, built in or from a package, imports it alone. """
# Imports
from collections.abc import Callable, Mapping
from ctypes import windll
from dataclasses import dataclass, field

from clairechan.link import PEER
from clairechan.report import Answer

# Constants
KEY_UP: int = 0x0002
""" `KEYEVENTF_KEYUP`, the flag of a key release for `keybd_event`. """
CORE_WAIT_S: float = 10.0
""" How long an action waits for the app's other process to do its part. """


# Classes
@dataclass(frozen=True)
class Parameter:
	""" An argument of an action, as the session reads it in the tool's schema. The action gets it as text, JSON for an array. """
	description: str
	kind: str = "string"
	""" Its JSON type. """
	required: bool = False
	choices: tuple[str, ...] = ()
	""" The values it takes, any when empty. """


@dataclass(frozen=True)
class Action:
	""" Something she does on the computer: the whole request matches `phrases`, or the session calls the tool `name`. """
	name: str
	description: str
	""" What the session reads to choose the tool. """
	run: Callable[[Mapping[str, str | None]], Answer]
	""" Carries the action out and returns what she says about it. """
	phrases: str = ""
	""" Its named groups are the arguments the request gives. Empty for a tool only the session calls. """
	parameters: Mapping[str, Parameter] = field(default_factory=dict[str, Parameter])
	threaded: bool = False
	""" Whether it runs on a thread of its own, taking seconds that would freeze the Qt thread. """
	spoken_only: bool = False
	""" Whether only the user's request can do it, never the session as a tool. """
	child: bool = False
	""" Whether the child sessions she starts may call it too. """
	group: str = ""
	""" The id of the group it belongs to, which its group's module sets. """


@dataclass(frozen=True)
class Group:
	""" A group of actions switched on and off together in the tool matrix, as a module declares it in `GROUP`.

	A module of actions, built in or named by an entry point of `clairechan.actions`, holds a `GROUP` and a list `ACTIONS`.
	"""
	id: str
	title: str
	""" Its name in the menu and in the hub. """
	theme: str = ""
	""" The id of the themed group it goes in by default, its own id when empty. """
	servers: tuple[str, ...] = ()
	""" The names of the MCP servers of the user that go with it, which join its themed group. """
	vital: bool = False
	""" Whether it can never be switched off, as she would no longer be able to stop or change her session. """


# Functions
def ask_core(kind: str, **fields: object) -> str:
	""" Has the app's other process do its part of an action, and returns what it says about it. """
	return PEER.ask(kind, **fields).result(CORE_WAIT_S)["text"]


def press(*keys: int, said: str) -> str:
	""" Presses the keys together and returns `said`. """
	for key in keys:
		windll.user32.keybd_event(key, 0, 0, 0)
	for key in reversed(keys):
		windll.user32.keybd_event(key, 0, KEY_UP, 0)
	return said

