""" Her core on sessions that play their part, with what it sends her face kept, for the tests of the core. """
# Imports
import time
from pathlib import Path
from types import SimpleNamespace
from typing import ClassVar

import pytest
from PySide6.QtCore import QObject, Signal
from stouputils.typing import JsonDict

import clairechan.app.core as app_module
import clairechan.app.permissions as permissions_module
from clairechan.app.sessions import cut
from clairechan.claude_code import hooks
from clairechan.config import Config
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.registry import Conversation, Registry
from clairechan.link import to_face
from clairechan.voice.correction import Corrector


# Classes
class Peer(QObject):
	""" Stands in for the link to her face, keeping what the core sends. """
	received = Signal(object)

	def __init__(self) -> None:
		super().__init__()
		self.sent: list[to_face.ToFace] = []

	def send(self, message: to_face.ToFace) -> None:
		self.sent.append(message)

	def kinds(self) -> list[type[to_face.ToFace]]:
		return [type(message) for message in self.sent]


class FakeSession(QObject):
	""" Stands in for a session, keeping the prompts and answers it is sent. """
	happened = Signal(object, object)
	stopped = Signal(object)
	stuck = Signal(object, str)
	terminal: bool = False

	def __init__(self, conversation: Conversation, account: Account, *_args: object, hand_off: bool) -> None:
		super().__init__()
		self.conversation, self.account = conversation, account
		self.hand_off = hand_off
		self.choice = conversation.choice
		self.busy = self.taking = self.hooks_running = False
		self.sent: list[str] = []
		self.answers: list[tuple[str, bool | None]] = []
		self.closed = False
		self.stops = 0
		self.started_at = 0.0
		self.active_at = time.monotonic()

	@property
	def occupied(self) -> bool:
		return self.busy or self.taking

	def stop_hooks_running(self) -> bool:
		return self.hooks_running

	def send(self, prompt: str, _images: object = ()) -> None:
		self.sent.append(prompt)
		self.taking = True

	def answer(self, request: str, _tool_input: JsonDict, *, allowed: bool | None, answers: dict[str, str] | None = None) -> None:
		self.answers.append((request, allowed))

	def on_hook(self, event: hooks.Event) -> None:
		self.busy, self.taking = isinstance(event, hooks.UserPromptSubmit), False

	def stop(self) -> None:
		self.stops += 1

	def close(self) -> None:
		self.closed = True

	def restart(self, _config: Config) -> None:
		pass


class Stub(QObject):
	""" Stands in for her face, the hook and tool servers, her ears and her voice, which these tests do not use. """
	posted = Signal(str, object)
	thought = Signal(str, object)
	urls: ClassVar[dict[str, str]] = {"main": "http://127.0.0.1:2/main", "child": "http://127.0.0.1:2/child"}
	url: str = "http://127.0.0.1:1"

	def __init__(self) -> None:
		super().__init__()
		self.config = Config.load()
		self.corrector = Corrector()
		self.applied = 0
		self.compactions: set[str] = set()

	def apply_changes(self) -> None:
		self.applied += 1

	def for_session(self, conversation: str) -> str:
		return self.urls["main"]

	def revoke(self, conversation: str) -> None:
		pass

	def offer(self, _tools: JsonDict) -> list[str]:
		""" Every session holds a stream, told its tools changed. """
		return []


# Functions
def started_core(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[app_module.Core, Peer]:
	""" Her core on two Claude accounts, its sessions `FakeSession`s, and the peer that keeps what it tells her face. """
	peer = Peer()
	for module in (app_module, app_module.desktop, permissions_module, cut):
		monkeypatch.setattr(module, "PEER", peer)
	monkeypatch.setattr(app_module, "Registry", lambda: Registry(tmp_path / "conversations.json", tmp_path / "session_id"))
	pool = Pool([Account("perso"), Account("pro", tmp_path / "pro")])
	monkeypatch.setattr(app_module, "Pool", SimpleNamespace(load=lambda: pool))
	core = app_module.Core(Stub(), Stub(), Stub(), Stub(), Stub(), engine=FakeSession)  # type: ignore[arg-type]
	return core, peer


def fake(session: object) -> FakeSession:
	assert isinstance(session, FakeSession)
	return session

