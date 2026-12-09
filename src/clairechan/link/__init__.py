""" The line between the app's two processes: one JSON message per line over a local socket, some of them asking for a reply.

`to_face.py` holds what the core tells her face and `to_core.py` what her face tells the core: one frozen `Struct` per message,
tagged with its `kind`. Each end decodes a line once, here, and its dispatcher matches on the class it gets.
"""
# Imports
import itertools
import logging
import threading
import time
from collections.abc import Callable
from concurrent.futures import Future

import msgspec
from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalSocket

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Classes
class Reply(msgspec.Struct, frozen=True, kw_only=True, omit_defaults=True, tag_field="kind", tag="reply"):
	""" The answer to a message that asked, from either end: it sets only what its question wants. """
	to: int
	""" The `ask` number of the message it answers. """
	text: str = ""
	""" What she says about what the question had done. """
	reason: str | None = None
	""" Why her tool must ask the user first, None when it need not. """
	content: list[dict[str, str]] = []
	""" The blocks of an MCP tool's result, in the format MCP gives them. """
	is_error: bool = msgspec.field(default=False, name="isError")
	""" Whether the tool failed. """


class Kind(msgspec.Struct):
	""" The `kind` a line says it is, to name the message that is dropped. """
	kind: str = ""


class Link(QObject):
	""" One end of the line. A message may be sent from any thread, and is received on the Qt thread. """
	received = Signal(object)
	""" A message of the other end, decoded: one of the `Message` of the module this end reads, `to_core` for the core. """
	outgoing = Signal(bytes)
	""" A line to write, which brings it to the Qt thread, the only one that may use the socket. """

	def __init__(self) -> None:
		super().__init__()
		self.socket: QLocalSocket | None = None
		self.decode: Callable[[bytes], msgspec.Struct] = msgspec.json.Decoder(Reply).decode
		self.encoder = msgspec.json.Encoder()
		self.waiting: list[bytes] = []
		""" Lines sent while the other end is away, written once it is back. """
		self.asked: dict[int, Future[Reply]] = {}
		self.numbers = itertools.count(time.time_ns())
		""" Never given twice, and out of the reach of the numbers of the process this one replaces, whose late replies may come. """
		self.lock = threading.Lock()
		self.outgoing.connect(self.write)

	def attach(self, socket: QLocalSocket, decode: Callable[[bytes], msgspec.Struct]) -> None:
		""" Takes the socket of the other end, which may have started again, and writes what waited for it.

		`decode` is the `DECODER.decode` of the module of the messages this end reads: both processes build `PEER` at import,
		so only the process that attaches it knows which end it is. """
		self.socket = socket
		self.decode = decode
		socket.readyRead.connect(self.read)
		socket.disconnected.connect(self.fail_asked)
		for line in self.waiting:
			socket.write(line)
		self.waiting = []

	def send(self, message: msgspec.Struct) -> None:
		self.outgoing.emit(self.encoder.encode(message) + b"\n")

	def ask(self, message: msgspec.Struct) -> Future[Reply]:
		""" Sends a message that has an `ask` field, set here, and returns the future its reply is set on, which a thread other
		than the Qt one may wait for. """
		answer: Future[Reply] = Future()
		with self.lock:
			number = next(self.numbers)
			self.asked[number] = answer
		self.send(msgspec.structs.replace(message, ask=number))
		return answer

	def fail_asked(self) -> None:
		""" The other end went away, with nobody left to answer what it was asked. """
		with self.lock:
			pending, self.asked = list(self.asked.values()), {}
		for answer in pending:
			answer.set_exception(ConnectionError("The other end went away"))

	def write(self, line: bytes) -> None:
		if self.socket and self.socket.state() == QLocalSocket.LocalSocketState.ConnectedState:
			self.socket.write(line)
		else:
			self.waiting.append(line)

	def read(self) -> None:
		while self.socket and self.socket.canReadLine():
			line = bytes(self.socket.readLine().data())
			try:
				message = self.decode(line)
			except msgspec.DecodeError as error:
				LOG.warning("Dropped a message of kind %s from the other end: %s", kind_of(line), error)
				continue
			match message:
				case Reply(to=number):
					# A reply to an end that has started again since it asked finds nothing waiting for it
					with self.lock:
						answer = self.asked.pop(number, None)
					if answer:
						answer.set_result(message)
				case _:
					self.received.emit(message)


# Functions
def kind_of(line: bytes) -> str:
	""" The kind a line says it is, `?` when it is no JSON object that has one.

	>>> kind_of(b'{"kind": "say", "text": 3}'), kind_of(b'{"text": "hi"}'), kind_of(b"hello")
	('say', '?', '?')
	"""
	try:
		return msgspec.json.decode(line, type=Kind).kind or "?"
	except msgspec.DecodeError:
		return "?"


# Constants
PEER: Link = Link()
""" The app's other process: the face for the core, the core for the face. """

