""" The hub's MCP server, at /mcp: the tools through which a session reads and changes the mind maps.

A machine's sessions reach it with a token of the `maps` role, which `clairechan-hub pair <machine> --role maps` gives
and the machine keeps in `maps.token` (`hub_protocol.settings.MAPS_TOKEN`). It answers JSON-RPC over plain HTTP posts,
which Claude Code's `http` transport speaks, and keeps no stream open.
"""
# Imports
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, assert_never

import msgspec
from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub import security
from clairechan.hub.maps import CHANGES_BYTES, change, create
from clairechan.hub.store import Device
from clairechan.hub.store.maps import Add, AnyChange, Idea, MindMap, Tree

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Classes
class MapList(msgspec.Struct, frozen=True):
	""" Lists the user's mind maps: the id each tool takes, the title, the number of ideas and when it last changed. """


class MapRead(msgspec.Struct, frozen=True):
	""" Reads a mind map as an indented outline, one idea per line with the id the changes name it by. """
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


async def call(hub: Hub, name: str, raw: dict[str, object]) -> str:
	""" What a tool answers.

	Raises:
		KeyError: The tool or the map does not exist.
		ValueError: The arguments are not those of the tool, or a change cannot be made.
	"""
	arguments = msgspec.convert(raw, TOOLS[name])
	match arguments:
		case MapList():
			return "\n".join(
				f"{entry.id}  {entry.title}  ({entry.ideas} ideas, changed {time.strftime(CHANGED, time.gmtime(entry.updated))})"
				for entry in hub.store.maps()
			) or "No map yet."
		case MapRead(map=map_id):
			mind_map = hub.store.mind_map(map_id)
			if mind_map is None:
				raise KeyError(map_id)
			return outline(mind_map, arguments.idea, arguments.depth)
		case MapChange(map=map_id, changes=changes):
			revision, made = await change(hub, map_id, changes)
			added = [done.idea.id for done in made if isinstance(done, Add)]
			return f"Done, revision {revision}." + (f" Added: {', '.join(added)}." if added else "")
		case MapCreate(title=title):
			return f"Created the map {await create(hub, [Idea(id='root', title=title.strip())])}, whose root is the idea root."
		case _:
			assert_never(arguments)


def outline(mind_map: MindMap, start: str, depth: int) -> str:
	""" A map, or the branch of one of its ideas, as the outline `map_read` gives.

	>>> ideas = [Idea(id="r", title="TODO"), Idea(id="a", parent="r", title="Two\\nlines", color="blue", note="Why")]
	>>> outline(MindMap(id="m", revision=3, ideas=[*ideas, Idea(id="b", parent="a", title="Deep")]), "", 1).splitlines()[1:]
	['- [r] TODO', '  - [a] Two\\\\nlines  (color: blue)', '    > Why', '    (1 more ideas below)']
	"""
	tree = Tree.of(mind_map.ideas)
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
		children = tree.children.get(idea_id, [])
		if depth and level >= depth and children:
			lines.append(f"{indent}  ({sum(1 for _ in tree.branch(idea_id)) - 1} more ideas below)")
			return
		for child in children:
			write(child, level + 1)

	write(start or mind_map.ideas[0].id, 0)
	return "\n".join(lines)


async def answer(hub: Hub, request: Rpc) -> dict[str, object]:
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
				text, failed = await call(hub, request.params.name, request.params.arguments), False
			except (KeyError, ValueError) as error:
				text, failed = f"Failed: {type(error).__name__} {error}", True
			result = {"content": [{"type": "text", "text": text}], "isError": failed}
		case "ping":
			result = {}
		case method:
			return {"jsonrpc": "2.0", "id": request.id, "error": {"code": -32601, "message": f"Unknown method {method}"}}
	return {"jsonrpc": "2.0", "id": request.id, "result": result}


def add_tools(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	@app.post("/mcp")
	async def mcp(request: Request) -> Response:
		if not authorize(request, "maps"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		rpc = await security.decoded(request, CHANGES_BYTES, Rpc)
		if isinstance(rpc, Response):
			return rpc
		return Response(status_code=202) if rpc.id is None else JSONResponse(await answer(hub, rpc))

	@app.get("/mcp")
	async def no_stream() -> Response:
		return Response(status_code=405)

