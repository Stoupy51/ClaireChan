""" The prompts a turn had not answered when a restart, a crash or an account at its limits cut it, told again to its session.

Claude Code writes "No response requested." after such a prompt as it resumes the session, and runs nothing.
"""
# Imports
import logging
import time
from typing import TYPE_CHECKING

from PySide6.QtCore import QTimer

from clairechan.app.hub_link.link import MACHINE
from clairechan.app.hub_link.prompts import echoes
from clairechan.app.sessions.session import Session
from clairechan.claude_code import hooks
from clairechan.conversations.registry import Conversation
from clairechan.hub_protocol.handoff import told_again
from clairechan.link import PEER, to_face

if TYPE_CHECKING:
	from clairechan.app.core import Core

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
SESSION_RETRY_S: float = 60.0
""" A Claude Code that stops sooner than this after it started is not started again, as it would stop again. """
HUB_WAIT_MS: int = 5000
""" How long the hub may take to tell its conversations as the app starts, one of which the server may have taken over. """


# Classes
class CutTurns:
	def __init__(self, core: Core) -> None:
		self.core = core
		self.cut = {each.id: each.unanswered for each in core.registry.conversations if each.unanswered}
		""" The prompts each conversation is to be told again, those of the last run of the app first. """
		self.sent: dict[str, list[str]] = {}
		""" The prompts the app gave each session, until the hook of theirs comes. """
		self.retried: set[str] = set()
		""" The conversations told again since a Claude Code died, until a turn of theirs ends. """

	def tell_again(self) -> None:
		""" Gives each conversation the prompts of its turn that was cut, once the hub said which ones another machine holds. """
		QTimer.singleShot(HUB_WAIT_MS if self.core.hub and not self.core.hub.known else 0, self.tell_all)

	def tell_all(self) -> None:
		known = self.core.hub.known if self.core.hub else {}
		for conversation_id in list(self.cut):
			prompts, conversation = self.cut.pop(conversation_id), self.core.registry.get(conversation_id)
			if not conversation:
				continue
			if conversation_id in known and known[conversation_id].runner not in ("", MACHINE):
				self.answered(conversation)
			else:
				self.tell(conversation, prompts)

	def tell(self, conversation: Conversation, prompts: list[str], history: str = "") -> None:
		conversation.unanswered = prompts + [text for text in conversation.unanswered if text not in prompts]
		self.core.registry.save()
		text = history + told_again(prompts)
		LOG.info("Conversation %s is told again %d prompts its last turn did not answer", conversation.id[:8], len(prompts))

		if conversation.parent:
			self.core.sisters.waiting_sisters.add(conversation.id)
		if self.core.hub:
			self.core.hub.expect(conversation, text, "app")
		self.sent.setdefault(conversation.id, []).append(text)
		self.core.session_of(conversation).send(text)

	def asked(self, conversation: Conversation, prompt: str) -> None:
		""" Keeps a prompt the app gives a session, which may wait for Claude Code to start or for the running turn. """
		if not prompt.startswith("/"):
			self.sent.setdefault(conversation.id, []).append(prompt)
			self.keep(conversation, [*conversation.unanswered, prompt])

	def withdrawn(self, conversation: Conversation, prompt: str) -> None:
		self.keep(conversation, [text for text in conversation.unanswered if text != prompt])

	def answered(self, conversation: Conversation) -> list[str]:
		""" Forgets the prompts of a turn that is over, and gives them. """
		prompts = conversation.unanswered
		self.retried.discard(conversation.id)
		self.sent.pop(conversation.id, None)
		if prompts:
			self.keep(conversation, [])
		return prompts

	def drop_running(self) -> None:
		""" Forgets the turn her voice's conversation runs, as she was told to stop everything.
		A prompt still waiting for Claude Code to start is kept. """
		if (session := self.core.sessions.get(self.core.registry.focused)) and session.busy:
			self.answered(session.conversation)

	def keep(self, conversation: Conversation, prompts: list[str]) -> None:
		conversation.unanswered = prompts
		self.core.registry.save()

	def on_hook(self, conversation: Conversation, event: hooks.Event) -> None:
		match event:
			case hooks.UserPromptSubmit(prompt=prompt):
				self.on_prompt(conversation, prompt)
			case hooks.Stop():
				self.answered(conversation)
			case _:
				# A failed turn may go on with another account, which `Core.on_happened` settles
				pass

	def on_prompt(self, conversation: Conversation, prompt: str) -> None:
		""" Keeps the prompt as its session took it, with the paths of its pictures, once when the app gave it. """
		sent = self.sent.get(conversation.id, [])
		if (found := max((text for text in sent if echoes(prompt, text)), key=len, default=None)) is None:
			self.keep(conversation, [*conversation.unanswered, prompt])
			return
		sent.remove(found)
		self.keep(conversation, [prompt if text == found else text for text in conversation.unanswered])

	def mark(self, conversation: Conversation) -> None:
		""" Has the prompts of a turn about to be cut told again by the next `tell_again`. """
		if conversation.unanswered:
			self.cut[conversation.id] = conversation.unanswered

	def on_session_died(self, session: Session) -> None:
		""" Starts again the Claude Code of the conversation her voice talks to, or of a turn it cut, told again once. """
		core, conversation = self.core, session.conversation
		if core.sessions.get(conversation.id) is not session:
			return
		core.lost(session)
		core.tools.revoke(conversation.id)
		cut = bool(conversation.unanswered) and not conversation.parent and conversation.id not in self.retried
		if conversation.id in core.sisters.waiting_sisters:
			core.sisters.finish_sister(conversation, "The session stopped unexpectedly.")
		del core.sessions[conversation.id]
		core.permissions.forget(session)

		focused = conversation.id == core.registry.focused
		if not (focused or cut):
			LOG.warning("Claude Code of the conversation %s stopped by itself", conversation.id[:8])
			return
		if time.monotonic() - session.started_at < SESSION_RETRY_S:
			LOG.error("Claude Code stopped right after it started: it is not started again before the next prompt")
			return

		LOG.warning("Claude Code of the conversation %s stopped by itself: starting it again", conversation.id[:8])
		core.session_of(conversation)
		if focused:
			PEER.send(to_face.SessionLost())
		if cut:
			self.retried.add(conversation.id)
			self.mark(conversation)
			self.tell_again()

