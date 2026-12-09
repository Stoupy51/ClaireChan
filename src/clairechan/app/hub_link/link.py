""" The PC's WebSocket to the hub, on a thread of its own, its messages relayed to the Qt thread. """
# Imports
import asyncio
import concurrent.futures
import json
import logging
import os
import queue
import threading
from pathlib import Path
from typing import cast

import stouputils as stp
from PySide6.QtCore import QObject, Signal
from stouputils.typing import JsonDict

from clairechan.app.hub_link.explorer import locate_shown
from clairechan.claude_code import PROJECTS, transcripts
from clairechan.conversations.copies import Copier, Copies, Rules, Sent, lower_priority
from clairechan.hub_protocol.connection import Socket, serve
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
MACHINE: str = "pc"
""" The runner name of the PC, which its token was paired with, and which the hub prefers while it is connected. """
LOCAL: Path = Path(os.environ["LOCALAPPDATA"]) / "ClaireChan" if os.environ.get("LOCALAPPDATA") else APP_DATA
""" Where the PC keeps what only it needs: never in a roaming profile or in a folder synchronized elsewhere. """
SEND_WAIT_S: float = 60.0


# Classes
@stp.inheritable
class HubLink(QObject):
	""" The connection to the hub, kept on a thread of its own, its messages relayed to the Qt thread. """
	received = Signal(dict)
	opened = Signal()
	""" The connection opened, again after it was lost: the time to tell the hub which conversations the PC holds. """

	def __init__(self, token: str, url: str, rules: Rules | None = None, local: Path = LOCAL) -> None:
		super().__init__()
		self.token, self.url = token, url
		self.machine = MACHINE
		self.socket: Socket | None = None
		self.loop: asyncio.AbstractEventLoop | None = None
		self.copier = Copier(rules or Rules())
		self.mirror = Copies(local / "mirror")
		""" The copies of the conversations the other machines hold, which the PC resumes when one of them fails. """
		self.carried = Copies(local / "carried")
		""" Where the copy of a conversation that moves to the PC is put together before its session takes it. """
		self.waiting: queue.Queue[tuple[str, Path, str]] = queue.Queue()
		""" The conversations whose copy on the hub is to be brought up to date, with their transcript and folder. """
		self.copying: threading.Thread | None = None

	def start(self) -> None:
		threading.Thread(target=lambda: asyncio.run(serve(self, self.url, self.token)), daemon=True, name="hub").start()

	async def connected(self) -> None:
		self.loop = asyncio.get_running_loop()
		self.copier.lost()
		if self.socket:
			held = await asyncio.to_thread(lambda: self.mirror.held(self.mirror.conversations()))
			await self.socket.send(json.dumps({"kind": "mirror", "held": held}))
		self.opened.emit()

	async def handle(self, message: dict[str, object]) -> None:
		if self.copier.on_message(message) or await self.keep(message):
			return
		if message.get("kind") == "locate" and self.socket:
			# Answered here, off the Qt thread, as File Explorer takes about a second to tell what it shows
			items = [cast(JsonDict, item) for item in cast(list[object], message.get("items") or []) if isinstance(item, dict)]
			paths = await asyncio.to_thread(locate_shown, items)
			await self.socket.send(json.dumps({"kind": "located", "request": message.get("request"), "paths": paths}))
			return
		self.received.emit(message)

	async def keep(self, message: dict[str, object]) -> bool:
		""" Keeps here, off the Qt thread, the copies the hub sends: of a conversation another machine holds (`copy`, `uncopy`),
		or of one that moves to the PC (`carry`), put where her session resumes it once whole (`carried`). Says whether it was one. """
		conversation = str(message.get("conversation", ""))
		match message.get("kind"):
			case "copy":
				await asyncio.to_thread(self.mirror.write, "hub", message)
			case "uncopy":
				await asyncio.to_thread(self.mirror.delete, conversation)
			case "carry":
				await asyncio.to_thread(self.carried.write, "hub", message)
			case "carried":
				# Put in place before the Qt thread is told, which the prompt that follows reaches after
				if folder := await asyncio.to_thread(self.carried.files, conversation):
					where = Path(str(message.get("cwd") or "")) if message.get("cwd") else Path.home()
					await asyncio.to_thread(transcripts.place, str(message["session"]), folder, PROJECTS, where)
					self.copier.sent[conversation] = Sent(sizes=await asyncio.to_thread(self.carried.sizes, conversation))
					await asyncio.to_thread(self.carried.delete, conversation)
					self.received.emit(message)
			case _:
				return False
		return True

	def copy_later(self, conversation: str, transcript: Path, cwd: str = "") -> None:
		""" Has the hub's copy of a conversation brought up to date, on a thread of its own at a low priority. """
		self.waiting.put((conversation, transcript, cwd))
		if self.copying is None or not self.copying.is_alive():
			self.copying = threading.Thread(target=self.copy_waiting, daemon=True, name="copies")
			self.copying.start()

	def copy_waiting(self) -> None:
		lower_priority()
		while True:
			try:
				conversation, transcript, cwd = self.waiting.get(timeout=SEND_WAIT_S)
			except queue.Empty:
				return
			self.copier.known.wait()
			for piece in self.copier.pieces(conversation, transcript, cwd):
				if not self.send_now(piece):
					self.copier.lost()
					break

	def send_now(self, message: JsonDict) -> bool:
		""" Sends the hub a message from a thread other than the connection's, and says whether it went. """
		socket, loop = self.socket, self.loop
		if socket is None or loop is None:
			return False
		try:
			asyncio.run_coroutine_threadsafe(socket.send(json.dumps(message)), loop).result(SEND_WAIT_S)
		except (OSError, TimeoutError, concurrent.futures.CancelledError) as error:
			LOG.warning("A copy's piece could not reach the hub: %s", error)
			return False
		return True

	def send(self, kind: str, **fields: object) -> None:
		""" Sends a message from any thread, dropped while the hub is out of reach: it keeps its own history. """
		if self.socket and self.loop:
			asyncio.run_coroutine_threadsafe(self.socket.send(json.dumps({"kind": kind, **fields})), self.loop)

	def tell(self, conversation: str, kind: str, **fields: object) -> None:
		self.send("event", conversation=conversation, type=kind, **fields)

