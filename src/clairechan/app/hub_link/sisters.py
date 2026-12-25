""" What the hub is told of a sister session of the PC, and asks of it: what it runs with, and what fills its context. """
# Imports
import threading
from collections.abc import Callable, Iterable
from functools import partial
from typing import TYPE_CHECKING, assert_never

from clairechan.app.sessions.prompt import with_pictures
from clairechan.app.sessions.remote.measure import measure_copy
from clairechan.app.sessions.session import Session
from clairechan.claude_code import background
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import sisters, to_hub, to_runner
from clairechan.hub_protocol.connection import images_of
from clairechan.hub_protocol.sisters import CHILD_PREFIX
from clairechan.link import PEER, to_face

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import HubBridge

# Classes
class Teller(sisters.Teller):
	""" The PC's, which keeps the sister sessions with all of their steps, and measures their context. """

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

