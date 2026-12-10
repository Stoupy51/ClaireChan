""" The parts of ClaireChan a package installed beside it may replace, each by a subclass of the class that plays it.

A package declares, in the `clairechan.parts` group of its entry points, a role and the class that replaces it:

.. code-block:: toml

	[project.entry-points."clairechan.parts"]
	assistant = "my_package.assistant:MyAssistant"

The process that owns the role builds it with `part(role, default)`, which gives the default class or the packages' subclass.
Several packages replacing one role are combined through Python's method resolution order.
The last package of the `modules` setting wins, then the others by name, and each override calls `super()`.
A class that does not derive from the default is refused, and her face tells it.

What a subclass may count on is marked with stouputils' decorators: `@stp.inheritable` on the class of each role,
`@stp.overridable` on a method that does the job and may be replaced, `@stp.hook` on a method called at a fixed point,
which does nothing by default, and `@stp.abstract` on one a subclass must write. `marked` lists them, and
`tests/test_parts.py` keeps them in a snapshot, so that a change to this public API shows in a pull request.
"""
# Imports
import inspect
import logging
from collections.abc import Callable
from typing import Any, cast

from stouputils.typing.extension_points import HOOK_ATTRIBUTE, INHERITABLE_ATTRIBUTE, OVERRIDABLE_ATTRIBUTE

from clairechan import modules

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
GROUP: str = "clairechan.parts"
ABSTRACT: str = "stouputils.decorators.abstract@"
""" The start of the name stouputils gives the code of a method marked `@stp.abstract`. """
ROLES: dict[str, str] = {
	"windows": "clairechan.face.windows:Windows",
	"assistant": "clairechan.face.assistant:Assistant",
	"avatar": "clairechan.face.avatar:Avatar",
	"pill": "clairechan.face.avatar.pill:Pill",
	"bubble": "clairechan.face.bubble:Bubble",
	"tray": "clairechan.face.tray:Tray",
	"menu": "clairechan.face.menu:Menu",
	"core": "clairechan.app.core:Core",
	"hook_server": "clairechan.app.sessions.hook_server:HookServer",
	"stream_session": "clairechan.app.sessions.stream:StreamSession",
	"remote_session": "clairechan.app.sessions.remote.session:RemoteSession",
	"action_server": "clairechan.app.sessions.mcp_server:ActionServer",
	"listener": "clairechan.voice.listener:Listener",
	"voice": "clairechan.voice.speech:Voice",
	"translator": "clairechan.voice.japanese:Translator",
	"hub_link": "clairechan.app.hub_link.link:HubLink",
	"hub_bridge": "clairechan.app.hub_link.bridge:HubBridge",
}
""" Each role, with the class that plays it by default: her face's from `windows` to `menu`, the core's after. """
ORDER: list[str] = []
""" The `modules` setting: the names of the packages, in the order their parts apply, the last one winning. """


# Functions
def part[T: type[Any]](role: str, default: T) -> T:
	""" The class that plays `role`: `default`, or the subclasses of it the packages give, combined. """
	found: list[tuple[str, type[Any]]] = []
	for entry, replacement in modules.loaded(GROUP):
		if entry.name != role:
			continue
		package = entry.dist.name if entry.dist else entry.value.split(".")[0]
		if not (isinstance(replacement, type) and issubclass(replacement, default)):
			modules.problem(f"The {role} of {package} ({entry.value}) is no subclass of {default.__name__}, so it is left out")
			continue
		found.append((package, replacement))
	if not found:
		return default

	found.sort(key=lambda pair: (pair[0] in ORDER, ORDER.index(pair[0]) if pair[0] in ORDER else 0, pair[0]))
	classes = [replacement for _, replacement in reversed(found)]
	LOG.info("The %s is played by %s", role, ", ".join(f"{package}.{cls.__name__}" for package, cls in reversed(found)))
	if len(classes) == 1:
		return cast(T, classes[0])
	warn_masked(role, classes)
	return cast(T, type(default.__name__, tuple(classes), {"__module__": __name__}))


def warn_masked(role: str, classes: list[type[Any]]) -> None:
	""" Logs each method that several of `classes` replace while the one that wins does not call `super()`, masking the others. """
	for name in {name for cls in classes for name in vars(cls) if not name.startswith("__")}:
		owners = [cls for cls in classes if name in vars(cls)]
		winner = vars(owners[0])[name]
		code = getattr(winner, "__code__", None)
		if len(owners) > 1 and code is not None and "super" not in code.co_names:
			masked = ", ".join(cls.__qualname__ for cls in owners[1:])
			LOG.warning("The %s of %s masks the one of %s, as it calls no super()", name, owners[0].__qualname__, masked)


def marked(cls: type[Any]) -> list[str]:
	""" The members of `cls` a subclass may count on, its own and those inherited from ClaireChan, its public API as a role.

	>>> import stouputils as stp
	>>> @stp.inheritable
	... class Base:
	...     @stp.hook
	...     def after(self) -> None: ...
	...     @stp.overridable
	...     def run(self) -> None: ...
	...     @stp.abstract
	...     def make(self) -> None: ...
	>>> marked(Base)
	['abstract make(self) -> None', 'hook after(self) -> None', 'inheritable Base', 'overridable run(self) -> None']
	"""
	found = [f"inheritable {cls.__name__}"] if vars(cls).get(INHERITABLE_ATTRIBUTE) else []
	members: dict[str, Any] = {}
	for owner in reversed(cls.__mro__):
		if owner.__module__.startswith("clairechan"):
			members |= vars(owner)
	for name, member in members.items():
		function = member.fget if isinstance(member, property) else getattr(member, "__func__", member)
		if not callable(function):
			continue
		kinds = [
			kind for kind, flagged in (
				("hook", getattr(function, HOOK_ATTRIBUTE, False)),
				("overridable", getattr(function, OVERRIDABLE_ATTRIBUTE, False)),
				("abstract", getattr(getattr(function, "__code__", None), "co_name", "").startswith(ABSTRACT)),
			) if flagged
		]
		found.extend(f"{kind} {name}{signature(function)}" for kind in kinds)
	return sorted(found)


def signature(function: Callable[..., Any]) -> str:
	""" How a marked method is called, for the snapshot, so that a change of its parameters shows too.

	>>> signature(lambda text, *, ended=False: None)
	'(text, *, ended=False)'
	"""
	return str(inspect.signature(function))

