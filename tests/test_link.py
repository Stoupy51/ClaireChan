# Imports
import time
from concurrent.futures import Future

import pytest
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.link import Link


# Functions
def connect(app: QApplication, core: Link, server: QLocalServer) -> tuple[Link, QLocalSocket]:
	""" A face, new to the line: its link with the socket it connected with, taken by the core. """
	socket = QLocalSocket(app)
	socket.connectToServer(server.serverName())
	socket.waitForConnected()
	server.waitForNewConnection(1000)
	core.attach(server.nextPendingConnection())
	face = Link()
	face.attach(socket)
	return face, socket


def wait_for(pending: Future[JsonDict]) -> None:
	eventually(pending.done, "the call to be answered", timeout=5)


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
	answer = core.ask("reason")
	socket.disconnectFromServer()
	wait_for(answer)
	assert time.monotonic() - started < 1
	assert isinstance(answer.exception(), ConnectionError)


def test_a_reply_to_a_number_from_before_a_restart_resolves_nothing(
	app: QApplication, core: Link, server: QLocalServer,
) -> None:
	asked: list[int] = []
	face, socket = connect(app, core, server)

	def note(_kind: str, fields: JsonDict) -> None:
		asked.append(fields["ask"])

	core.received.connect(note)
	face.ask("reason")
	while not asked:
		app.processEvents()
	socket.disconnectFromServer()

	restarted, _socket = connect(app, core, server)
	answer = restarted.ask("reason")
	eventually(lambda: len(asked) == 2, "the two requests to reach the core")
	core.reply(asked[0], reason="late")
	core.reply(asked[1], reason="current")
	wait_for(answer)
	assert answer.result() == {"reason": "current"}

