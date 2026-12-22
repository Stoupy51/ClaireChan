""" The PC's actions called by the sessions of the other machines, which the hub hands to the PC. """
# Imports
import json
from pathlib import Path

import msgspec
from fastapi.testclient import TestClient
from hub_clients import decoded, ears, receive_until, runner, send
from starlette.testclient import WebSocketTestSession
from stouputils.typing import JsonDict

from clairechan.hub.server import create_app
from clairechan.hub.store import Store
from clairechan.hub_protocol import to_hub, to_runner

# Constants
TIMER: dict[str, object] = {"name": "timer", "description": "Starts a timer.", "inputSchema": {"type": "object"}}
MATRIX: to_hub.Matrix = to_hub.Matrix(revision=1, off=[], themes=[], remote=[TIMER])
CALL: msgspec.Raw = msgspec.Raw(b'{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"timer","arguments":{"amount":2}}}')
PRESS: msgspec.Raw = msgspec.Raw(b'{"hook_event_name":"PreToolUse","tool_name":"mcp__clairechan__press","tool_input":{"element":3}}')


# Functions
def asked(socket: WebSocketTestSession, server: to_runner.McpServer, request: msgspec.Raw) -> JsonDict:
	""" What the hub answers a session of another machine, without the PC. """
	send(socket, to_hub.Mcp(call="c", request=request, server=server))
	return json.loads(bytes(answer_of(socket).answer))


def answer_of(socket: WebSocketTestSession) -> to_runner.McpAnswer:
	message = decoded(receive_until(socket, "mcp_answer"))
	assert isinstance(message, to_runner.McpAnswer)
	return message


def test_the_pc_answers_a_call_of_the_servers_session_and_only_that_session_gets_the_answer(client: TestClient, store: Store) -> None:
	with (
		runner(client, store.pair("pc", "runner")) as pc, runner(client, store.pair("server", "runner")) as server,
		runner(client, store.pair("wsl", "runner")) as wsl,
	):
		send(pc, MATRIX)
		requests: dict[to_runner.McpServer, msgspec.Raw] = {"clairechan": CALL, "ask_first": PRESS}
		for name, request in requests.items():
			send(server, to_hub.Mcp(call=name, request=request, server=name))
			call = decoded(receive_until(pc, "mcp_call"))
			assert call == to_runner.McpCall(runner="server", call=name, server=name, request=request)
			# A runner that is not the PC answers for nobody
			send(wsl, to_runner.McpAnswer(call=name, answer=msgspec.Raw(b'"forged"'), runner="server"))
			assert asked(wsl, "clairechan", msgspec.Raw(b'{"id":1,"method":"ping"}'))["result"] == {}
			send(pc, to_runner.McpAnswer(call=name, answer=msgspec.Raw(b'"done"'), runner="server"))
			answer = answer_of(server)
			assert (answer.call, bytes(answer.answer)) == (name, b'"done"')


def test_the_pcs_tools_stay_listed_while_it_is_away_and_their_calls_are_refused(
	client: TestClient, store: Store, tmp_path: Path,
) -> None:
	with runner(client, store.pair("pc", "runner")) as pc:
		send(pc, MATRIX)
		send(pc, to_hub.Mcp(call="read", request=msgspec.Raw(b'{"id":1,"method":"ping"}')))
		receive_until(pc, "mcp_answer")

	app = create_app(store, ["127.0.0.0/8"], ears, machines=tmp_path / "machines.toml")
	with TestClient(app, client=("127.0.0.1", 50000)) as again, runner(again, store.pair("server", "runner")) as server:
		listed = asked(server, "clairechan", msgspec.Raw(b'{"id":1,"method":"tools/list"}'))
		assert listed["result"]["tools"] == [TIMER]
		called = asked(server, "clairechan", CALL)["result"]
		assert called["isError"] and "The PC is not connected" in called["content"][0]["text"]
		assert asked(server, "ask_first", PRESS)["hookSpecificOutput"]["permissionDecision"] == "deny"

