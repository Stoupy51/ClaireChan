""" The tool matrix: which tools her sessions get, as the user switched them in `tools.toml`.

It has three levels. A themed group (Minecraft, Blender, Browser...) holds groups of her actions and MCP servers of the user;
each of those holds its tools. A switch is named by its path: `minecraft`, `minecraft/minecraft`, `minecraft/minecraft/minecraft_quit`.
Switching a level off switches off what it holds, without forgetting the switches below it, which apply again once it is back on.

The themed groups come from the groups of actions, each in the theme its module names, its own by default.
The file may declare others, or the same ones differently, in `[groups.<id>]` tables, which win: a group of actions or a server
it names leaves its default theme. A server no theme names goes to `other`. A vital group of actions is never switched off.

Without the file, everything is on, as before the matrix. Nothing here needs Qt, so that the core, the face and the hub share it.

.. code-block:: toml

	revision = 3
	off = ["minecraft", "blender/blender/generate_video"]

	[groups.blender]
	title = "Blender"
	servers = ["blender"]
"""
# Imports
import json
import tomllib
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import cast

from stouputils.typing import JsonDict

from clairechan.claude_code import mcp_servers
from clairechan.config import APP_DATA

# Constants
FILE: Path = APP_DATA / "tools.toml"
OTHER: str = "other"
""" The themed group of the servers no other names. """
SEPARATOR: str = "/"


# Classes
@dataclass(frozen=True)
class Group:
	""" A group of actions switched on and off together in the tool matrix, as a module of actions declares it in `GROUP`.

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


@dataclass(frozen=True)
class Theme:
	""" A themed group: the groups of actions and the MCP servers it holds, by id and by name. """
	id: str
	title: str
	actions: tuple[str, ...] = ()
	servers: tuple[str, ...] = ()


@dataclass(frozen=True)
class Layout:
	""" Where each group of actions and each server stands in the matrix, for the groups and servers there are now. """
	themes: tuple[Theme, ...]
	theme_of: dict[str, str]
	""" The id of the theme of each group of actions and each server. """
	titles: dict[str, str]
	""" The title of each group of actions. """
	vital: frozenset[str]
	""" The groups of actions that are never switched off. """


@dataclass(frozen=True)
class Matrix:
	""" What `tools.toml` holds: the switches turned off, its themed groups, and the `revision` each change raises. """
	revision: int = 0
	off: frozenset[str] = frozenset()
	declared: tuple[Theme, ...] = field(default=())

	def is_on(self, path: str) -> bool:
		""" Whether the switch at `path` and every one above it are on.

		>>> matrix = Matrix(off=frozenset({"blender/blender/look"}))
		>>> matrix.is_on("blender/blender/look"), matrix.is_on("blender/blender/look_more")
		(False, True)
		>>> matrix.switched("blender", False).is_on("blender/blender")
		False
		"""
		parts = path.split(SEPARATOR)
		return not any(SEPARATOR.join(parts[:depth]) in self.off for depth in range(1, len(parts) + 1))

	def switched(self, path: str, on: bool) -> Matrix:
		""" The matrix with the switch at `path` set, and a new revision.

		>>> Matrix().switched("minecraft", False).switched("minecraft", True)
		Matrix(revision=2, off=frozenset(), declared=())
		"""
		off = self.off - {path} if on else self.off | {path}
		return replace(self, revision=self.revision + 1, off=frozenset(off))

	def layout(self, groups: Iterable[Group], servers: Iterable[str] = ()) -> Layout:
		""" The themed groups of these groups of actions and servers: the declared ones, then the default ones, then `other`.

		>>> def G(id, theme="", servers=(), vital=False): return Group(id, id.title(), theme, servers, vital)
		>>> matrix = Matrix(declared=(Theme("games", "Games", actions=("minecraft",), servers=("unityMCP",)),))
		>>> groups = [G("minecraft"), G("timer", servers=("blender",)), G("session", vital=True)]
		>>> layout = matrix.layout(groups, ["blender", "unityMCP", "bot"])
		>>> [(theme.id, theme.actions, theme.servers) for theme in layout.themes]  # doctest: +NORMALIZE_WHITESPACE
		[('games', ('minecraft',), ('unityMCP',)), ('timer', ('timer',), ('blender',)),
		('session', ('session',), ()), ('other', (), ('bot',))]
		"""
		groups = list(groups)
		themes = {theme.id: theme for theme in self.declared}
		claimed = {item for theme in self.declared for item in (*theme.actions, *theme.servers)}
		for group in groups:
			if group.id not in claimed:
				theme_id = group.theme or group.id
				theme = themes.get(theme_id) or Theme(theme_id, group.title if theme_id == group.id else theme_id.capitalize())
				new = tuple(server for server in group.servers if server not in claimed)
				themes[theme_id] = replace(theme, actions=(*theme.actions, group.id), servers=(*theme.servers, *new))
				claimed.update((group.id, *new))
		if loose := tuple(server for server in dict.fromkeys(servers) if server not in claimed):
			other = themes.get(OTHER) or Theme(OTHER, "Other")
			themes[OTHER] = replace(other, servers=(*other.servers, *loose))
		theme_of = {item: theme.id for theme in themes.values() for item in (*theme.actions, *theme.servers)}
		titles = {group.id: group.title for group in groups}
		return Layout(tuple(themes.values()), theme_of, titles, frozenset(group.id for group in groups if group.vital))

	def action_on(self, layout: Layout, group: str, name: str) -> bool:
		""" Whether the action `name` of the group of actions `group` is on. """
		return group in layout.vital or self.is_on(SEPARATOR.join((layout.theme_of.get(group, group), group, name)))

	def server_on(self, layout: Layout, server: str, tool: str = "") -> bool:
		""" Whether the MCP server, or one of its tools, is on. """
		return self.is_on(SEPARATOR.join(filter(None, (layout.theme_of.get(server, OTHER), server, tool))))

	def deny_rules(self, layout: Layout, servers: Mapping[str, Iterable[str]]) -> list[str]:
		""" The rules that deny the sessions the servers and the tools of servers switched off.

		>>> where = Matrix().layout([], ["blender", "bot"])
		>>> Matrix(off=frozenset({"other/blender/look", "other/bot"})).deny_rules(where, {"blender": ["look", "see"], "bot": ["send"]})
		['mcp__blender__look', 'mcp__bot']
		"""
		rules: list[str] = []
		for server, tools in servers.items():
			if not self.server_on(layout, server):
				rules.append(mcp_servers.deny_rule(server))
			else:
				rules += [mcp_servers.deny_rule(server, tool) for tool in tools if not self.server_on(layout, server, tool)]
		return rules

	def as_json(self) -> JsonDict:
		""" The matrix as `from_json` reads it back. """
		return {
			"revision": self.revision, "off": sorted(self.off),
			"groups": {theme.id: theme_json(theme) for theme in self.declared},
		}


# Functions
def load(path: Path | None = None) -> Matrix:
	""" The matrix the file holds, `FILE` by default, everything on without it.

	Raises:
		ValueError: The file is no TOML, or holds a value of the wrong type.
	"""
	path = path or FILE
	try:
		text = path.read_text(encoding="utf-8")
	except FileNotFoundError:
		return Matrix()
	try:
		return from_json(tomllib.loads(text))
	except (tomllib.TOMLDecodeError, TypeError, AttributeError) as error:
		raise ValueError(f"{path.name}: {error}") from error


def from_json(values: JsonDict) -> Matrix:
	""" The matrix of a parsed `tools.toml`, or of the JSON the hub keeps of it.

	>>> from_json({"revision": 2, "off": ["unity"], "groups": {"unity": {"title": "Unity", "servers": ["unityMCP"]}}}).declared
	(Theme(id='unity', title='Unity', actions=(), servers=('unityMCP',)),)
	"""
	revision, off, groups = values.get("revision", 0), values.get("off", []), values.get("groups", {})
	if not isinstance(revision, int) or not isinstance(groups, dict):
		raise TypeError("revision is a number and groups a table")
	declared: list[Theme] = []
	for id, table in cast(dict[str, object], groups).items():
		if not isinstance(table, dict):
			raise TypeError(f"groups.{id} is not a table")
		fields = cast(JsonDict, table)
		title = fields.get("title", id)
		declared.append(Theme(id, str(title), strings(fields.get("actions", [])), strings(fields.get("servers", []))))
	return Matrix(revision, frozenset(strings(off)), tuple(declared))


def strings(values: object) -> tuple[str, ...]:
	""" The strings of a list of a parsed file, which holds nothing else. """
	if not isinstance(values, list):
		raise TypeError(f"{values!r} is not a list")
	items = cast(list[object], values)
	if not all(isinstance(item, str) for item in items):
		raise TypeError(f"{values!r} is not a list of strings")
	return tuple(str(item) for item in items)


def save(matrix: Matrix, path: Path | None = None) -> None:
	""" Writes the matrix in the file, `FILE` by default, which it creates when need be. """
	path = path or FILE
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text(dumps(matrix), encoding="utf-8")


def dumps(matrix: Matrix) -> str:
	""" The matrix as TOML, its strings written as JSON writes them, which TOML reads alike.

	>>> print(dumps(Matrix(1, frozenset({"unity"}), (Theme("unity", "Unity", servers=("unityMCP",)),))).strip())
	revision = 1
	off = ["unity"]
	<BLANKLINE>
	[groups.unity]
	title = "Unity"
	actions = []
	servers = ["unityMCP"]
	"""
	lines = [f"revision = {matrix.revision}", f"off = {json.dumps(sorted(matrix.off), ensure_ascii=False)}"]
	for theme in matrix.declared:
		key = theme.id if theme.id.isidentifier() else json.dumps(theme.id, ensure_ascii=False)
		lines += ["", f"[groups.{key}]"]
		lines += [f"{key} = {json.dumps(value, ensure_ascii=False)}" for key, value in theme_json(theme).items()]
	return "\n".join(lines) + "\n"


def tree(matrix: Matrix, layout: Layout, tools: Mapping[str, list[str]]) -> JsonDict:
	""" The matrix as the hub shows it: each themed group with the groups of actions and servers it holds and their tools,
	the vital groups of actions left out, and the switches turned off.

	>>> where = Matrix().layout([Group("timer", "Timers"), Group("session", "Session", vital=True)], ["bot"])
	>>> shown = tree(Matrix(3, frozenset({"other/bot"})), where, {"timer": ["timer"], "bot": ["send"]})
	>>> shown["themes"]  # doctest: +NORMALIZE_WHITESPACE
	[{'id': 'timer', 'title': 'Timers', 'items': [{'id': 'timer', 'title': 'Timers', 'tools': ['timer']}]},
	{'id': 'other', 'title': 'Other', 'items': [{'id': 'bot', 'title': 'bot', 'tools': ['send']}]}]
	"""
	themes: list[JsonDict] = []
	for theme in layout.themes:
		held = [(group, layout.titles.get(group, group)) for group in theme.actions if group not in layout.vital]
		held += [(server, server) for server in theme.servers]
		if held:
			items = [{"id": item, "title": title, "tools": list(tools.get(item, []))} for item, title in held]
			themes.append({"id": theme.id, "title": theme.title, "items": items})
	return {"revision": matrix.revision, "off": sorted(matrix.off), "themes": themes}


def group_json(group: Group) -> JsonDict:
	return {"id": group.id, "title": group.title, "theme": group.theme, "servers": list(group.servers), "vital": group.vital}


def group_from_json(values: JsonDict) -> Group:
	""" A group of actions as `group_json` wrote it, for the core, which loads no actions.

	>>> group_from_json(group_json(Group("minecraft", "Minecraft", servers=("mc",))))
	Group(id='minecraft', title='Minecraft', theme='', servers=('mc',), vital=False)
	"""
	return Group(values["id"], values["title"], values["theme"], tuple(values["servers"]), bool(values["vital"]))


def theme_json(theme: Theme) -> JsonDict:
	return {"title": theme.title, "actions": list(theme.actions), "servers": list(theme.servers)}

