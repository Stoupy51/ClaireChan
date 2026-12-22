""" What the sessions of the runners call over MCP: the mind maps, which the hub answers itself, and the actions of the PC.

A runner, or the PC's core, serves them to its sessions on its own loopback (`hub_protocol/mcp_relay.py`) and relays each
request over its connection to the hub. The hub hands the calls of the PC's actions to the PC, whose answer it passes on.
It lists them itself, from what the PC last told, so that a session started while the PC is away has them once it is back.
"""
# Imports
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import TYPE_CHECKING

import msgspec
import stouputils as stp

from clairechan.claude_code import hooks
from clairechan.hub.maps import tools
from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
AWAY: str = "The PC is not connected: its tools answer only while it is."
PC_NOTE: str = "These tools act on the user's PC, not on the machine you run on: a path they give is a path of the PC."


# Classes
class Params(msgspec.Struct, frozen=True, rename="camel"):
	protocol_version: str = ""
	name: str = ""
	arguments: dict[str, object] = {}


class Rpc(msgspec.Struct, frozen=True):
	method: str
	id: int | str | None = None
	""" None for a notification, which gets no answer. """
	params: Params = Params()


@dataclass(frozen=True)
class Server:
	""" An MCP server as its sessions see it. """
	name: str
	tools: list[dict[str, object]]
	call: Callable[[str, dict[str, object]], Awaitable[str | list[dict[str, str]]]]
	""" What a tool answers, from its name and arguments. A `KeyError` or a `ValueError` tells the session it failed. """
	instructions: str = ""


# Functions
async def on_message(hub: Hub, machine: str, message: to_hub.Mcp | to_runner.McpAnswer) -> None:
	""" Answers a session of `machine`, hands its call to the PC, or passes the PC's answer on to the machine that called. """
	match message:
		case to_runner.McpAnswer(runner=runner):
			if machine == "pc" and runner:
				await hub.send_runner(runner, message)
			return
		case to_hub.Mcp(server="maps"):
			maps = Server("clairechan-maps", tools.tool_list(), partial(tools.call, hub, machine=machine))
			answer = await answer_rpc(maps, message.request)
		case to_hub.Mcp():
			if await hand_to_pc(hub, machine, message):
				return
			if message.server == "ask_first":
				answer = msgspec.Raw(hooks.tool_decision("deny", AWAY))
			else:
				answer = await answer_rpc(Server("clairechan", hub.pc_tools, refuse, PC_NOTE), message.request)
	await hub.send_runner(machine, to_runner.McpAnswer(call=message.call, answer=answer))


async def hand_to_pc(hub: Hub, machine: str, message: to_hub.Mcp) -> bool:
	""" Has the PC answer what only it can, and says whether it will. """
	if message.server != "ask_first" and method_of(message.request) != "tools/call":
		return False
	call = to_runner.McpCall(runner=machine, call=message.call, server=message.server, request=message.request)
	# A PC that told no tools may be too old to know the message, and would never answer it
	return bool(hub.pc_tools) and await hub.send_runner("pc", call)


def method_of(request: msgspec.Raw) -> str:
	try:
		return msgspec.json.decode(request, type=Rpc).method
	except msgspec.DecodeError:
		return ""


async def refuse(_name: str, _arguments: dict[str, object]) -> str:
	raise ValueError(AWAY)


async def answer_rpc(server: Server, request: msgspec.Raw) -> msgspec.Raw:
	""" The answer to a JSON-RPC request, `null` for a notification. """
	try:
		rpc = msgspec.json.decode(request, type=Rpc)
	except msgspec.DecodeError as error:
		return msgspec.Raw(msgspec.json.encode({"jsonrpc": "2.0", "id": None, "error": {"code": -32600, "message": str(error)}}))
	return msgspec.Raw(msgspec.json.encode(None if rpc.id is None else await respond(server, rpc)))


async def respond(server: Server, request: Rpc) -> dict[str, object]:
	""" The JSON-RPC answer to a request that has an id. """
	result: dict[str, object]
	match request.method:
		case "initialize":
			result = {
				"protocolVersion": request.params.protocol_version, "capabilities": {"tools": {}},
				"serverInfo": {"name": server.name, "version": "1"}, "instructions": server.instructions,
			}
		case "tools/list":
			result = {"tools": server.tools}
		case "tools/call":
			try:
				reply, failed = await server.call(request.params.name, request.params.arguments), False
			except (KeyError, ValueError) as error:
				reply, failed = f"Failed: {type(error).__name__} {error}", True
			result = {"content": [{"type": "text", "text": reply}] if isinstance(reply, str) else reply, "isError": failed}
		case "ping":
			result = {}
		case method:
			return {"jsonrpc": "2.0", "id": request.id, "error": {"code": -32601, "message": f"Unknown method {method}"}}
	return {"jsonrpc": "2.0", "id": request.id, "result": result}


def pc_tools_file(hub: Hub) -> Path:
	return hub.store.path.with_name("pc_tools.json")


def keep_pc_tools(hub: Hub, listed: list[dict[str, object]]) -> None:
	""" Keeps the tools the PC lets the other machines call, for the sessions that start while it is away. """
	hub.pc_tools = listed
	with stp.super_open(pc_tools_file(hub), "w") as file:
		file.write(msgspec.json.encode(listed).decode())

