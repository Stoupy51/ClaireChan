""" The MCP tools through which a session reads and changes the mind maps, says the idea it works on and reads what the others do,
which `hub/mcp.py` serves. """
# Imports
import asyncio
import time
from typing import TYPE_CHECKING, assert_never

import msgspec

from clairechan.hub import live_view
from clairechan.hub.live_view import told
from clairechan.hub.maps import change, create
from clairechan.hub.store.maps import Add, AnyChange, Idea, MindMap, Tree
from clairechan.hub_protocol.pictures import IMAGES, local_picture

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Classes
class MapList(msgspec.Struct, frozen=True):
	""" Lists the user's mind maps: the id each tool takes, the title, the number of ideas and when it last changed. """


class MapRead(msgspec.Struct, frozen=True):
	""" Reads an outline with idea ids and the first four attached pictures. Read a branch to see its pictures. """
	map: str
	idea: str = ""
	""" The idea whose branch to read, the root when empty. """
	depth: int = 0
	""" How many levels below it to show, 0 for all. """


class MapChange(msgspec.Struct, frozen=True):
	""" Changes a mind map, all the changes or none, which the user sees at once on every device.
	An added idea takes the id given, a new one when empty, and a later change of the same call may name it. """
	map: str
	changes: list[AnyChange]


class MapCreate(msgspec.Struct, frozen=True):
	""" Creates a mind map holding its root only, and gives its id. """
	title: str


class MapWork(msgspec.Struct, frozen=True):
	""" Tells the user which idea of a mind map you work on now: they see you on that idea and follow you from it.
	Call it when your task comes from an idea, and again when you move to another. """
	map: str
	idea: str


class LiveSessions(msgspec.Struct, frozen=True):
	""" Lists the sessions that work or ended a turn lately, on every machine: the model of each, the idea it works on,
	how far its steps are and what it did last. """


# Constants
TOOLS: dict[str, type[MapList | MapRead | MapChange | MapCreate | MapWork | LiveSessions]] = {
	"map_list": MapList, "map_read": MapRead, "map_change": MapChange, "map_create": MapCreate, "map_work": MapWork,
	"live_sessions": LiveSessions,
}
""" Each tool by its name, as the struct of its arguments, whose docstrings describe the tool and its fields. """
CHANGED: str = "%Y-%m-%d %H:%M UTC"
MARKS: tuple[str, ...] = ("task", "due", "icons", "color", "shape", "side", "at", "boundary", "image", "theme", "line", "font")
""" The fields of an idea its line of the outline gives in brackets when they are set. """


# Functions
def tool_list() -> list[dict[str, object]]:
	""" The tools as `tools/list` gives them, each with the JSON schema of its arguments. """
	tools: list[dict[str, object]] = []
	for name, arguments in TOOLS.items():
		_schemas, components = msgspec.json.schema_components([arguments], ref_template="#/$defs/{name}")
		schema = components.pop(arguments.__name__)
		tools.append({
			"name": name, "description": schema.pop("description"),
			"inputSchema": schema | {"type": "object"} | ({"$defs": components} if components else {}),
		})
	return tools


async def call(hub: Hub, name: str, raw: dict[str, object], machine: str) -> str | list[dict[str, str]]:
	""" What a tool answers to a session of `machine`.

	Raises:
		KeyError: The tool or the map does not exist.
		ValueError: The arguments are not those of the tool, or a change cannot be made.
	"""
	arguments = msgspec.convert(raw, TOOLS[name])
	match arguments:
		case MapList():
			return "\n".join(
				f"{entry.id}  {entry.title}  ({entry.ideas} ideas, changed {time.strftime(CHANGED, time.gmtime(entry.updated))})"
				for entry in hub.store.maps() if not entry.deleted
			) or "No map yet."
		case MapRead(map=map_id):
			mind_map = hub.store.mind_map(map_id)
			if mind_map is None:
				raise KeyError(map_id)
			text, names = outline(mind_map, arguments.idea, arguments.depth)
			content = [{"type": "text", "text": text}]
			for filename in names[:IMAGES]:
				path = hub.store.image(filename)
				if path and (picture := await asyncio.to_thread(local_picture, path.parent, path.name)):
					content.append({"type": "text", "text": filename})
					content.append({"type": "image", "mimeType": picture.type, "data": picture.data})
			return content
		case MapChange(map=map_id, changes=changes):
			revision, made = await change(hub, map_id, changes, machine)
			added = [done.idea.id for done in made if isinstance(done, Add)]
			return f"Done, revision {revision}." + (f" Added: {', '.join(added)}." if added else "")
		case MapCreate(title=title):
			return f"Created the map {await create(hub, [Idea(id='root', title=title.strip())])}, whose root is the idea root."
		case MapWork(map=map_id, idea=idea):
			mind_map = hub.store.mind_map(map_id)
			if mind_map is None:
				raise KeyError(map_id)
			# The hub ties the idea to the conversation from this call as the session's machine tells it, not from here
			return f"The user sees you on {' > '.join(live_view.path_of(Tree.of(mind_map.ideas), idea)).replace('\n', ' ')}."
		case LiveSessions():
			return told.listing(hub)
		case _:
			assert_never(arguments)


def outline(mind_map: MindMap, start: str, depth: int) -> tuple[str, list[str]]:
	""" A map, or the branch of one of its ideas, as the outline `map_read` gives.

	>>> ideas = [Idea(id="r", title="TODO"), Idea(id="a", parent="r", title="Two\\nlines", color="blue", task="todo", note="Why")]
	>>> text, images = outline(MindMap(id="m", revision=3, ideas=[*ideas, Idea(id="b", parent="a", title="Deep")]), "", 1)
	>>> text.splitlines()[1:]
	['- [r] TODO', '  - [a] Two\\\\nlines  (task: todo, color: blue)', '    > Why', '    (1 more ideas below)']
	"""
	tree = Tree.of(mind_map.ideas)
	images: list[str] = []
	lines = [
		f"Map {mind_map.id}, revision {mind_map.revision}. "
		'Line breaks inside a title are written \\n, a note follows its idea as "> " lines, and its comments as "# " ones.',
	]

	def write(idea_id: str, level: int) -> None:
		idea, indent = tree.idea(idea_id), "  " * level
		lines.append(f"{indent}- [{idea.id}] {idea.title.replace('\n', '\\n')}{marks(idea)}")
		lines.extend(f"{indent}  > {line}" for line in idea.note.splitlines())
		lines.extend(f"{indent}  # {comment.by or 'user'}: {comment.text.replace('\n', '\\n')}" for comment in idea.comments)
		if idea.image and idea.image not in images:
			images.append(idea.image)

		children = tree.children.get(idea_id, [])
		if depth and level >= depth and children:
			lines.append(f"{indent}  ({sum(1 for _ in tree.branch(idea_id)) - 1} more ideas below)")
			return
		for child in children:
			write(child, level + 1)

	write(start or mind_map.ideas[0].id, 0)
	return "\n".join(lines), images


def marks(idea: Idea) -> str:
	""" What an idea has besides its title, its note and its comments, in the brackets that end its line of the outline.

	>>> from clairechan.hub.store.maps import Link
	>>> marks(Idea(id="a", task="done", links=(Link(to="b", label="then"),)))
	'  (task: done, link to b: then)'
	"""
	found = [f"{name}: {value}" for name in MARKS if (value := getattr(idea, name))]
	found += ["collapsed"] if idea.collapsed else []
	found += [f"file: {file.name}" for file in idea.files]
	found += [f"link to {link.to}" + (f": {link.label}" if link.label else "") for link in idea.links]
	return f"  ({', '.join(found)})" if found else ""

