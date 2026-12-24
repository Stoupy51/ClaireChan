""" What the hub is told of a sister session of the PC, and asks of it: what it runs with, and what fills its context. """
# Imports
import threading
from collections.abc import Callable, Iterable
from functools import partial
from typing import TYPE_CHECKING, assert_never

import msgspec

from clairechan.app.sessions.prompt import with_pictures
from clairechan.app.sessions.remote.measure import measure_copy
from clairechan.app.sessions.session import Session
from clairechan.claude_code import background
from clairechan.conversations.accounts import Pool
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import steps, to_hub, to_runner
from clairechan.hub_protocol.connection import images_of
from clairechan.link import PEER, to_face

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import HubBridge

# Constants
CHILD_PREFIX: str = "child-"
""" Put before the id `claude --bg` gives a child session to make its conversation's id on the hub. """
STEPS_BYTES: int = 4_000_000
""" The most a message's steps take, unless one alone is larger. The hub hangs up on a message over its `MESSAGE_BYTES`. """


# Classes
class Teller:
	""" Tells the hub what the sister sessions run with, and the steps of theirs that it does not keep yet. """

	def __init__(self, send: Callable[[to_hub.Child], None], pool: Pool) -> None:
		self.send, self.pool = send, pool
		self.kept: dict[str, list[str]] = {}
		""" The digests of the steps the hub keeps of each conversation, as it told them, then as they are sent. """

	def on_held(self, kept: dict[str, list[str]], children: Iterable[to_hub.Child]) -> None:
		""" Takes what the hub keeps, told each time the connection opens, and sends it what it missed. """
		self.kept = kept
		for child in children:
			self.tell(child)

	def opened(self, conversation_id: str, child: to_hub.Child | None, tell: Callable[[to_hub.Context], None]) -> None:
		""" The hub asks for a sister session's context as a client opens it, which may not have run since the app started,
		as after a reboot of the PC: it is told what it runs with, and measured when followed. """
		self.send(self.with_choice(to_hub.Child(conversation=conversation_id)))
		if child:
			# The copy takes none of the child's settings by itself, its window among them
			env = self.pool.environment_of(child.session)
			settings = background.settings_of(conversation_id.removeprefix(CHILD_PREFIX), env)
			copy = partial(measure_copy, child.session, folder_of(child.cwd), env, tell, ["--settings", settings] if settings else [])
			threading.Thread(target=copy, daemon=True, name="context").start()

	def tell(self, child: to_hub.Child) -> None:
		""" Sends the state of a session, given with all of its steps, and those the hub lacks.
		Their screenshots may fill several messages, each following the one before. """
		child = self.with_choice(child)
		told = steps.digests(child.events)
		first = steps.shared(told, self.kept.get(child.conversation, []))
		if first < len(told):
			self.kept[child.conversation] = told

		size = 0
		for number in range(first, len(told)):
			length = len(to_hub.ENCODER.encode(child.events[number]))
			if number > first and size + length > STEPS_BYTES:
				self.send(msgspec.structs.replace(child, start=first, events=child.events[first:number]))
				first, size = number, 0
			size += length
		self.send(msgspec.structs.replace(child, start=first, events=child.events[first:]))

	def with_choice(self, child: to_hub.Child) -> to_hub.Child:
		""" With what its session runs with, as the job kept by the Claude account that holds it tells, empty when none does. """
		child_id = child.conversation.removeprefix(CHILD_PREFIX)
		configs = dict.fromkeys([None, *(account.config for account in self.pool.accounts if account.engine == "claude")])
		found = (background.flags_of(child_id, {"CLAUDE_CONFIG_DIR": str(config)} if config else {}) for config in configs)
		choice = background.choice_of(next((flags for flags in found if flags), list[str]()))
		return msgspec.structs.replace(child, model=choice.model, effort=choice.effort)


# Functions
def leave_running(message: to_runner.Background, session: Session | None) -> None:
	""" Has the commands a turn waits for go on in the background: her `session` does it itself,
	and her face types it into a sister session, which none of the core's runs. """
	if session:
		session.background()
	elif message.conversation.startswith(CHILD_PREFIX):
		PEER.send(to_face.LeaveRunning(id=message.conversation.removeprefix(CHILD_PREFIX)))


def on_message(message: to_runner.ChildPrompt | to_runner.Model | to_runner.Promote) -> None:
	""" Has her face, which holds the terminals of the sister sessions, do what the hub asks of one. A choice restarts it:
	typed into it, `/model` and `/effort` would change the defaults of its account too. """
	if not message.conversation.startswith(CHILD_PREFIX):
		return
	child_id = message.conversation.removeprefix(CHILD_PREFIX)
	match message:
		case to_runner.ChildPrompt(text=text, images=images):
			PEER.send(to_face.TellChild(id=child_id, text=with_pictures(text, images_of(images))))
		case to_runner.Promote():
			PEER.send(to_face.ReleaseChild(id=child_id))
		case to_runner.Model(model=model, effort=effort, autocompact=window):
			if model or effort or window:
				PEER.send(to_face.RestartChild(id=child_id, model=model, effort=effort, window=window))
		case _:
			assert_never(message)


def promote(bridge: HubBridge, conversation_id: str) -> None:
	""" Makes a sister session whose process ended one of the PC's conversations, resumed on the account that holds it. """
	bridge.child_sessions.pop(conversation_id, None)
	if conversation := bridge.taken(conversation_id):
		conversation.account = bridge.core.pool.holder_of(conversation.session).name
		bridge.core.registry.save()
		bridge.adopt(conversation)
		bridge.on_session(conversation)

