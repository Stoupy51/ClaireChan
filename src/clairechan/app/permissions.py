""" The permission requests of her sessions that wait for the user: the number her face is given for each, and what becomes of it. """
# Imports
from dataclasses import dataclass
from typing import TYPE_CHECKING

import msgspec
from PySide6.QtCore import QObject

from clairechan.app.sessions.session import Session
from clairechan.conversations.permission import answered
from clairechan.conversations.registry import Registry, name
from clairechan.link import PEER, to_face

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import HubBridge


# Classes
@dataclass(frozen=True)
class OpenRequest:
	""" A permission request of a session that waits for the user's answer, with what her face was told of it. """
	session: Session
	id: str
	""" What the session names it by. """
	shown: to_face.Permission


class Permissions(QObject):
	""" The requests her sessions wait on, which her face asks aloud and the hub's devices show. """

	def __init__(self, registry: Registry, hub: HubBridge | None) -> None:
		super().__init__()
		self.registry, self.hub = registry, hub
		self.open: dict[int, OpenRequest] = {}
		""" The requests that wait for the user's answer, by the number her face was given. """
		self.count = 0
		""" How many requests her face was given, the number of the last one: a number is never given twice,
		so that a late answer never reaches a newer request. """

	def add(self, session: Session, request: str, tool: str, tool_input: dict[str, object]) -> None:
		""" A session asks the user's permission: her face is given it under a new number, and the hub is told. """
		self.count += 1
		title = "" if session.conversation.id == self.registry.focused else name(session.conversation)
		shown = to_face.Permission(request=self.count, tool=tool, input=tool_input, title=title)
		self.open[self.count] = OpenRequest(session, request, shown)
		PEER.send(shown)
		if self.hub:
			self.hub.on_asked(session.conversation, request, tool, tool_input)

	def answer(self, number: int, *, allowed: bool | None, answers: dict[str, str] | None = None) -> None:
		""" Gives the session that waits the user's answer: True or False, with the `answers` picked for a question. None says her
		voice takes no answer any more: the request stays open, for the phone or a click on her to answer, but for a terminal
		session without the hub, which nobody else answers than Claude Code's own dialog. """
		if not (asked := self.open.get(number)):
			return
		session, tool_input = asked.session, asked.shown.input
		if allowed is not None:
			del self.open[number]
			session.answer(asked.id, answered(tool_input, answers) if answers else tool_input, allowed)
		elif not self.hub and session.terminal:
			del self.open[number]
			session.answer(asked.id, tool_input, None)
			PEER.send(to_face.PermissionExpired(request=number, open=True))

	def answer_by_id(self, conversation: str, request: str, *, allowed: bool, answers: dict[str, str] | None) -> int | None:
		""" Answers the request that a conversation's session names by its own id, as another device does: its number, None when
		none waits. """
		for number, asked in self.open.items():
			if asked.session.conversation.id == conversation and asked.id == request:
				self.answer(number, allowed=allowed, answers=answers)
				return number
		return None

	def expire(self, session: Session, request: str) -> None:
		""" Has her face and the hub drop a request its session gave up on, refused or left to Claude Code's own dialog. """
		for number, asked in list(self.open.items()):
			if asked.session is session and asked.id == request:
				del self.open[number]
				PEER.send(to_face.PermissionExpired(request=number, open=session.terminal))
				if self.hub:
					self.hub.on_expired(session.conversation, request)

	def forget(self, session: Session) -> None:
		""" Has her face stop asking the requests of a session that ended its turn or stopped, whose answer reaches nobody. """
		for number, asked in list(self.open.items()):
			if asked.session is session:
				del self.open[number]
				PEER.send(to_face.PermissionExpired(request=number))

	def replay(self) -> None:
		""" Gives a face that started again the requests still open, which it shows without asking them aloud again. """
		for asked in self.open.values():
			PEER.send(msgspec.structs.replace(asked.shown, open=True))

