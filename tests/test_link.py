# Imports
import logging
import time

import pytest
from claude_hooks import event
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication
from waiting import eventually

from clairechan.link import Link, Reply, to_core, to_face


# Functions
def connect(app: QApplication, core: Link, server: QLocalServer) -> tuple[Link, QLocalSocket]:
	""" A face, new to the line: its link with the socket it connected with, taken by the core. """
	socket = QLocalSocket(app)
	socket.connectToServer(server.serverName())
	socket.waitForConnected()
	server.waitForNewConnection(1000)
	core.attach(server.nextPendingConnection(), to_core.DECODER.decode)
	face = Link()
	face.attach(socket, to_face.DECODER.decode)
	return face, socket


@pytest.fixture
def core(app: QApplication) -> Link:
	return Link()


@pytest.fixture
def server(app: QApplication) -> QLocalServer:
	server = QLocalServer(app)
	server.listen(f"ClaireChan-test-link-{id(server)}")
	return server


def test_a_question_fails_at_once_when_the_other_end_goes_away(
	app: QApplication, core: Link, server: QLocalServer,
) -> None:
	_face, socket = connect(app, core, server)
	started = time.monotonic()
	answer = core.ask(to_face.Reason(tool="Bash", input={}))
	socket.disconnectFromServer()
	eventually(answer.done, "the call to be answered")
	assert time.monotonic() - started < 1
	assert isinstance(answer.exception(), ConnectionError)


def test_a_reply_to_a_number_from_before_a_restart_resolves_nothing(
	app: QApplication, core: Link, server: QLocalServer,
) -> None:
	asked: list[int] = []
	face, socket = connect(app, core, server)

	def note(message: to_core.Message) -> None:
		assert isinstance(message, to_core.Converse)
		asked.append(message.ask)

	core.received.connect(note)
	face.ask(to_core.Converse(op="list"))
	eventually(lambda: asked, "the first request to reach the core")
	socket.disconnectFromServer()

	restarted, _socket = connect(app, core, server)
	answer = restarted.ask(to_core.Converse(op="list"))
	eventually(lambda: len(asked) == 2, "the two requests to reach the core")
	core.send(Reply(to=asked[0], text="late"))
	core.send(Reply(to=asked[1], text="current"))
	eventually(answer.done, "the call to be answered")
	assert answer.result() == Reply(to=asked[1], text="current")


def test_a_line_that_does_not_decode_is_logged_and_dropped_and_the_next_message_still_arrives(
	app: QApplication, core: Link, server: QLocalServer, caplog: pytest.LogCaptureFixture,
) -> None:
	face, _socket = connect(app, core, server)
	arrived: list[to_face.Message] = []
	face.received.connect(arrived.append)
	assert core.socket
	core.socket.write(b'{"kind": "nonsense"}\n{"kind": "focus"}\n')
	core.send(to_face.Stopped())
	with caplog.at_level(logging.WARNING, logger="clairechan"):
		eventually(lambda: arrived, "the message after the lines that do not decode to arrive")
	assert arrived == [to_face.Stopped()]
	assert [record.getMessage().split(":")[0] for record in caplog.records] == [
		"Dropped a message of kind nonsense from the other end",
		"Dropped a message of kind focus from the other end",
	]


def test_a_hook_event_crosses_the_line_as_the_event_it_is(app: QApplication, core: Link, server: QLocalServer) -> None:
	face, _socket = connect(app, core, server)
	arrived: list[to_face.Message] = []
	face.received.connect(arrived.append)
	stop = event("Stop", last_assistant_message="Fait.")
	core.send(to_face.Hook(event=stop))
	eventually(lambda: arrived, "the hook to arrive")
	assert arrived == [to_face.Hook(event=stop)]

