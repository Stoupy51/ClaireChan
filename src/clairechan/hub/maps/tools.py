""" The hub's MCP tools, through which a session reads and changes the mind maps.

A runner, or the PC's core, serves them to its sessions on its own loopback (`hub_protocol/mcp_relay.py`) and relays each
JSON-RPC request over its connection to the hub, which answers it here: a session needs no token of its own.
"""
# Imports
import asyncio
import time
from typing import TYPE_CHECKING, assert_never

import msgspec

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


class Params(msgspec.Struct, frozen=True, rename="camel"):
	protocol_version: str = ""
	name: str = ""
	arguments: dict[str, object] = {}


class Rpc(msgspec.Struct, frozen=True):
	method: str
	id: int | str | None = None
	""" None for a notification, which gets no answer. """
	params: Params = Params()


# Constants
TOOLS: dict[str, type[MapList | MapRead | MapChange | MapCreate]] = {
	"map_list": MapList, "map_read": MapRead, "map_change": MapChange, "map_create": MapCreate,
}
""" Each tool by its name, as the struct of its arguments, whose docstrings describe the tool and its fields. """
CHANGED: str = "%Y-%m-%d %H:%M UTC"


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
		case _:
			assert_never(arguments)


def outline(mind_map: MindMap, start: str, depth: int) -> tuple[str, list[str]]:
	""" A map, or the branch of one of its ideas, as the outline `map_read` gives.

	>>> ideas = [Idea(id="r", title="TODO"), Idea(id="a", parent="r", title="Two\\nlines", color="blue", note="Why")]
	>>> text, images = outline(MindMap(id="m", revision=3, ideas=[*ideas, Idea(id="b", parent="a", title="Deep")]), "", 1)
	>>> text.splitlines()[1:]
	['- [r] TODO', '  - [a] Two\\\\nlines  (color: blue)', '    > Why', '    (1 more ideas below)']
	"""
	tree = Tree.of(mind_map.ideas)
	images: list[str] = []
	lines = [
		f"Map {mind_map.id}, revision {mind_map.revision}. "
		'Line breaks inside a title are written \\n, a note follows its idea as "> " lines.',
	]

	def write(idea_id: str, level: int) -> None:
		idea, indent = tree.idea(idea_id), "  " * level
		marks = [f"{name}: {value}" for name in ("color", "shape", "side", "image") if (value := getattr(idea, name))]
		marks += ["collapsed"] if idea.collapsed else []
		lines.append(f"{indent}- [{idea.id}] {idea.title.replace('\n', '\\n')}" + (f"  ({', '.join(marks)})" if marks else ""))
		lines.extend(f"{indent}  > {line}" for line in idea.note.splitlines())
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


async def relayed(hub: Hub, machine: str, request: msgspec.Raw) -> msgspec.Raw:
	""" The answer to a JSON-RPC request a session of `machine` sent through its runner, `null` for a notification. """
	try:
		rpc = msgspec.json.decode(request, type=Rpc)
	except msgspec.DecodeError as error:
		return msgspec.Raw(msgspec.json.encode({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": str(error)}}))
	return msgspec.Raw(msgspec.json.encode(None if rpc.id is None else await answer(hub, rpc, machine)))


async def answer(hub: Hub, request: Rpc, machine: str) -> dict[str, object]:
	""" The JSON-RPC answer to a request that has an id. """
	result: dict[str, object]
	match request.method:
		case "initialize":
			result = {
				"protocolVersion": request.params.protocol_version, "capabilities": {"tools": {}},
				"serverInfo": {"name": "clairechan-maps", "version": "1"},
			}
		case "tools/list":
			result = {"tools": tool_list()}
		case "tools/call":
			try:
				reply, failed = await call(hub, request.params.name, request.params.arguments, machine), False
			except (KeyError, ValueError) as error:
				reply, failed = f"Failed: {type(error).__name__} {error}", True
			result = {"content": [{"type": "text", "text": reply}] if isinstance(reply, str) else reply, "isError": failed}
		case "ping":
			result = {}
		case method:
			return {"jsonrpc": "2.0", "id": request.id, "error": {"code": -32601, "message": f"Unknown method {method}"}}
	return {"jsonrpc": "2.0", "id": request.id, "result": result}

