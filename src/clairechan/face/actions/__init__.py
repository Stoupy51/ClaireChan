""" What she does on the computer: said aloud as the phrases of an action, or called by the session as an MCP tool.

A request that is exactly one of an action's phrases is done at once, any other goes to Claude.
No small local model sits between them, nor a local vision model for screenshots.
They would take too many resources beside Whisper and games.
The actions come in groups, one module each, which the tool matrix switches on and off (`clairechan.matrix`).
The built-in groups are the modules of `BUILT_IN`.
A package installed beside ClaireChan adds its own through the entry points of `clairechan.actions`,
each naming a module that holds a `GROUP` and a list `ACTIONS`, as the built-in ones do.
An action of a package that has the name of an earlier one takes its place. A module that fails to load, or holds no group,
is skipped, and her face tells it.
"""
# Imports
import re
from dataclasses import replace
from importlib import import_module
from types import ModuleType

from stouputils.typing import is_generic_instance

from clairechan import matrix, modules
from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.phrases import match_phrase

# Constants
ENTRY_GROUP: str = "clairechan.actions"
BUILT_IN: tuple[str, ...] = (
	"screen", "meeting", "conversations", "session", "agents", "dream", "keys", "everyday", "desktop", "minecraft", "hidden",
)
""" The modules of the built-in groups, in the order their phrases are tried. They are not entry points, so that an install
whose metadata predates a new group still has it. """


# Functions
def loaded_groups() -> list[tuple[Group, list[Action]]]:
	""" Each group of actions with its actions, the built-in ones first, then those of the packages by entry point name. """
	found: list[tuple[str, object]] = [(name, import_module(f"{__name__}.{name}")) for name in BUILT_IN]
	found += [(entry.name, module) for entry, module in modules.loaded(ENTRY_GROUP)]
	groups: list[tuple[Group, list[Action]]] = []
	for name, module in found:
		if checked := checked_group(name, module):
			groups.append(checked)
	return groups


def checked_group(name: str, module: object) -> tuple[Group, list[Action]] | None:
	""" The group of the module and its actions, marked with the group's id, or None with a problem told. """
	group, actions = getattr(module, "GROUP", None), getattr(module, "ACTIONS", None)
	if not isinstance(module, ModuleType) or not isinstance(group, Group) or not is_generic_instance(actions, list[Action]):
		modules.problem(f"The actions of {name} hold no GROUP and list of ACTIONS, so they are left out")
		return None
	return group, [replace(action, group=group.id) for action in actions]


def combined(groups: list[tuple[Group, list[Action]]]) -> list[Action]:
	""" The actions of every group, in order, an action taking the place of an earlier one of the same name. """
	actions: dict[str, Action] = {}
	for _group, listed in groups:
		for action in listed:
			actions[action.name] = action
	return list(actions.values())


def find(name: str) -> Action:
	return next(action for action in ACTIONS if action.name == name)


def layout() -> matrix.Layout:
	""" Where the groups of actions and the MCP servers known stand in the current matrix. """
	return CURRENT[0].layout((group for group, _ in GROUPS), SERVERS)


def enabled() -> list[Action]:
	""" The actions the matrix leaves on, in order. """
	where = layout()
	return [action for action in ACTIONS if CURRENT[0].action_on(where, action.group, action.name)]


def phrases() -> dict[str, re.Pattern[str]]:
	""" The phrases of the actions on, by their names. """
	names = {action.name for action in enabled()}
	return {name: phrase for name, phrase in PHRASES.items() if name in names}


def route(request: str) -> tuple[Action, dict[str, str | None]] | None:
	""" The action on whose phrases are the whole request, with the punctuation around it, and the arguments it gives.

	>>> route("Capture l'écran 2.")[0].name, route("Capture l'écran 2.")[1]["screen"]
	('screenshot', '2')
	>>> route("Passe en Opus !")[0].name, route("Passe en Opus !")[1]["model"]
	('model', 'Opus')
	>>> route("Arrête la transcription.")[0].name, route("Il en est où ?")[0].name, route("Lis mon presse-papier.")[0].name
	('meeting_stop', 'agent_progress', 'clipboard_read')
	>>> route("Nouvelle conversation sur la météo.")[1]["title"], route("Passe sur la conversation des tests !")[1]["name"]
	('la météo', 'des tests')
	>>> route("Mets pause, puis ouvre Spotify.") is None
	True
	"""
	found = match_phrase(phrases(), request)
	return (find(found[0]), found[1].groupdict()) if found else None


def reload_matrix() -> bool:
	""" Reads `tools.toml` again, and says whether it changed.

	Raises:
		ValueError: The file is broken; the matrix read before stays.
	"""
	new = matrix.load()
	changed = new != CURRENT[0]
	CURRENT[0] = new
	return changed


def switch(path: str, on: bool) -> None:  # noqa: FBT001 # a switch row's callback, which receives its state by position
	""" Sets the switch at `path` of the matrix and writes it, for her face to apply once it sees the file change. """
	CURRENT[0] = CURRENT[0].switched(path, on=on)
	matrix.save(CURRENT[0])


# Constants
GROUPS: list[tuple[Group, list[Action]]] = loaded_groups()
""" Every group of actions with its actions. """
ACTIONS: list[Action] = combined(GROUPS)
""" Every action, switched on or not, tried in order. """
PHRASES: dict[str, re.Pattern[str]] = {
	action.name: re.compile(action.phrases, re.IGNORECASE) for action in ACTIONS if action.phrases
}
""" The phrase of each action that can be said aloud, by its name. """
SERVERS: dict[str, list[str]] = {}
""" The MCP servers of the user the sessions load, with their tools, as the core last told them. """
CURRENT: list[matrix.Matrix] = [matrix.Matrix()]
""" The matrix in force, read from `tools.toml` as her face starts and whenever the file changes. """

__all__: list[str] = ["ACTIONS", "GROUPS", "PHRASES", "Action", "Group", "Parameter", "find", "route"]

