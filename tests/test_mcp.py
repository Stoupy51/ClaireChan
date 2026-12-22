""" The actions offered to the sessions as MCP tools, their calls crossing the link between the app's two processes. """
# Imports
import json
import queue
import urllib.error
import urllib.request
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
from typing import override

import msgspec
import pytest
from PySide6.QtGui import QImage
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.app.hub_link.remote_tools import RemoteTools
from clairechan.app.sessions.mcp_server import ActionServer
from clairechan.conversations.copies import Rules
from clairechan.face import actions
from clairechan.face.actions import ACTIONS, find, tools
from clairechan.face.actions.report import Picture
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.link import Link, Reply, to_core, to_face
from clairechan.matrix import Matrix


# Functions
@pytest.fixture
def links(app: QApplication) -> tuple[Link, Link]:
	""" The two ends of a line: the core's, which a face connects to, and that face's. """
	server = QLocalServer(app)
	server.listen(f"ClaireChan-test-{id(server)}")
	face_socket = QLocalSocket(app)
	face_socket.connectToServer(server.serverName())
	face_socket.waitForConnected()
	server.waitForNewConnection(1000)
	core, face = Link(), Link()
	core.attach(server.nextPendingConnection(), to_core.DECODER.decode)
	face.attach(face_socket, to_face.DECODER.decode)
	return core, face


def post(url: str, method: str, params: JsonDict) -> JsonDict:
	body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method, "params": params}).encode()
	with urllib.request.urlopen(urllib.request.Request(url, body, {"Content-Type": "application/json"})) as response:
		return json.load(response)


def wait_for[T](pending: Future[T]) -> T:
	eventually(pending.done, "the call to be answered")
	return pending.result()


def test_a_tool_call_crosses_the_link_and_each_role_reaches_only_its_tools(app: QApplication, links: tuple[Link, Link]) -> None:
	core, face = links
	def run(call: to_face.Message) -> None:
		assert isinstance(call, to_face.Tool)
		face.send(Reply(to=call.ask, content=[{"type": "text", "text": f"tool {call.name} {call.arguments}"}]))
	face.received.connect(run)
	server = ActionServer(core)
	server.offer({"main": tools.listed(child=False), "child": tools.listed(child=True)})

	with ThreadPoolExecutor() as pool:
		listed = wait_for(pool.submit(post, server.urls["child"], "tools/list", {}))
		called = wait_for(pool.submit(post, server.urls["main"], "tools/call", {"name": "timer", "arguments": {"amount": 2}}))
		refused = wait_for(pool.submit(post, server.urls["child"], "tools/call", {"name": "timer", "arguments": {}}))

	assert [tool["name"] for tool in listed["result"]["tools"]] == [action.name for action in ACTIONS if action.child]
	assert called["result"]["content"] == [{"type": "text", "text": "tool timer {'amount': 2}"}]
	assert refused["error"]["message"] == "Unknown tool timer"
	with pytest.raises(urllib.error.HTTPError) as error:
		post(server.urls["main"] + "x", "tools/list", {})
	error.value.close()


def test_another_machine_calls_only_the_tools_left_to_it_and_never_one_that_would_keep_its_conversation_on_the_pc(
	app: QApplication, links: tuple[Link, Link], monkeypatch: pytest.MonkeyPatch,
) -> None:
	core, face = links
	def run(call: to_face.Message) -> None:
		assert isinstance(call, to_face.Tool)
		face.send(Reply(to=call.ask, content=[{"type": "text", "text": f"tool {call.name}"}]))
	face.received.connect(run)
	monkeypatch.setattr(actions, "CURRENT", [Matrix(off=frozenset({"keys"}))])
	server = ActionServer(core)
	server.offer({"main": tools.listed(child=False), "remote": tools.remote()})
	sent: queue.Queue[to_hub.Frame] = queue.Queue()
	reasons = {"mcp__clairechan__press": "It sends."}
	rules = Rules(private_tools=("mcp__clairechan__clipboard_",))
	remote = RemoteTools(server, lambda tool, _input: reasons.get(tool), rules, sent.put)

	def answered(kind: to_runner.McpServer, request: JsonDict) -> JsonDict | None:
		remote.answer(to_runner.McpCall(runner="server", call="c", server=kind, request=msgspec.Raw(json.dumps(request).encode())))
		eventually(lambda: not sent.empty(), "the answer")
		message = sent.get()
		assert isinstance(message, to_runner.McpAnswer) and message.runner == "server"
		return json.loads(bytes(message.answer))

	def called(name: str) -> JsonDict:
		return answered("clairechan", {"id": 1, "method": "tools/call", "params": {"name": name, "arguments": {}}}) or {}

	offered = {tool["name"] for tool in remote.offered()}
	assert {"timer", "read_window", "press", "screenshot"} <= offered
	assert called("timer")["result"]["content"] == [{"type": "text", "text": "tool timer"}]
	for name in ("mute", "clipboard_read", "minecraft_start", "child_session", "hidden_click"):
		assert name not in offered and "error" in called(name)

	event: JsonDict = {
		"hook_event_name": "PreToolUse", "session_id": "s", "transcript_path": "s.jsonl",
		"tool_name": "mcp__clairechan__press", "tool_input": {"element": 3},
	}
	decision = answered("ask_first", event) or {}
	assert decision["hookSpecificOutput"]["permissionDecisionReason"] == "It sends."
	assert answered("ask_first", event | {"tool_name": "mcp__clairechan__fill"}) is None


def test_a_session_holding_a_stream_is_told_the_tools_changed_and_the_others_have_to_restart(links: tuple[Link, Link]) -> None:
	server = ActionServer(links[0])
	listed = tools.listed(child=False)
	assert server.offer({"main": listed[:1], "child": listed[:1]}) == []

	with urllib.request.urlopen(server.urls["main"]) as stream:
		eventually(lambda: server.streams, "the stream to be registered")
		assert server.offer({"main": listed, "child": listed}) == ["child"]
		assert stream.readline() == b"event: message\n"
		sent = json.loads(stream.readline().removeprefix(b"data: "))
		assert sent == {"jsonrpc": "2.0", "method": "notifications/tools/list_changed"}


def test_a_stream_closing_as_the_tools_are_offered_does_not_make_another_one_miss_them(links: tuple[Link, Link]) -> None:
	server = ActionServer(links[0])
	listed = tools.listed(child=False)
	server.offer({"main": listed[:1]})

	class Closing(queue.Queue[JsonDict]):
		""" The queue of a stream whose session goes away as it is told. """
		@override
		def put(self, item: JsonDict, block: bool = True, timeout: float | None = None) -> None:
			server.streams.remove(("main", self))
			super().put(item, block, timeout)

	closing, kept = Closing(), queue.Queue[JsonDict]()
	server.streams.extend([("main", closing), ("main", kept)])
	server.offer({"main": listed})
	assert not kept.empty()


def test_a_sister_session_finds_her_tools_at_the_same_address_once_the_app_started_again(links: tuple[Link, Link]) -> None:
	first = ActionServer(links[0])
	first.server.shutdown()
	first.server.server_close()
	second = ActionServer(links[0])
	assert second.urls["child"] == first.urls["child"]
	assert second.urls["main"] != first.urls["main"]


def test_her_tools_move_to_another_port_while_a_program_holds_theirs(links: tuple[Link, Link]) -> None:
	first, beside = ActionServer(links[0]), ActionServer(links[0])
	assert beside.urls["child"] != first.urls["child"]


def test_a_tool_tells_the_types_of_its_arguments() -> None:
	schema = tools.tool(find("timer"))["inputSchema"]
	assert schema["required"] == ["amount"]
	unit = {"type": "string", "description": "minutes by default.", "enum": ("seconds", "minutes", "hours")}
	assert schema["properties"]["unit"] == unit


def test_a_tool_shows_the_picture_it_made_shrunk(tmp_path: Path) -> None:
	image = QImage(4000, 1000, QImage.Format.Format_RGB32)
	image.fill(0)
	image.save(str(tmp_path / "screen.png"))
	text, shown = tools.content(Picture(said="Captured.", path=tmp_path / "screen.png"))
	assert text == {"type": "text", "text": "Captured."}
	assert shown["mimeType"] == "image/jpeg"
	assert tools.content(Picture(said="Captured.", path=tmp_path / "missing.png")) == [text]

