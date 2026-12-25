""" What the hub is told of a sister session of the PC, and asks of it: what it runs with, and what fills its context. """
# Imports
import threading
from collections.abc import Callable, Iterable
from functools import partial
from typing import TYPE_CHECKING, assert_never

from clairechan.app.sessions.remote.measure import measure_copy
from clairechan.claude_code import background, terminal
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import sisters, to_hub, to_runner
from clairechan.hub_protocol.connection import images_of
from clairechan.hub_protocol.events import with_pictures
from clairechan.hub_protocol.sisters import job_of
from clairechan.link import PEER, to_face

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import HubBridge

# Constants
type Asked = (
	to_runner.ChildPrompt | to_runner.Model | to_runner.Promote | to_runner.Stop | to_runner.Background | to_runner.Context
	| to_runner.Verdict
)
""" What the hub asks of a sister session, as of any conversation. """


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
			settings = background.settings_of(job_of(conversation_id), env)
			copy = partial(measure_copy, child.session, folder_of(child.cwd), env, tell, ["--settings", settings] if settings else [])
			threading.Thread(target=copy, daemon=True, name="context").start()


# Functions
def on_verdict(bridge: HubBridge, message: to_runner.Verdict) -> None:
	""" Answers a permission request from another device: one of her conversations', which her face then stops asking,
	or a sister session's. """
	if not bridge.core.registry.get(message.conversation):
		on_message(bridge, message)
		return
	answer = bridge.core.permissions.answer_by_id
	number = answer(message.conversation, message.request, allowed=message.allowed, answers=message.answers)
	if number is not None:
		bridge.settled.emit(number)


def on_message(bridge: HubBridge, message: Asked) -> None:
	""" Has her face, which holds the terminals of the sister sessions, do what the hub asks of one. A choice restarts it:
	typed into it, `/model` and `/effort` would change the defaults of its account too. """
	conversation_id, entry = message.conversation, bridge.known.get(message.conversation)
	# The same message makes one of her conversations a sister session, and a sister session a conversation
	if isinstance(message, to_runner.Promote) and entry and not entry.child and bridge.core.registry.get(conversation_id):
		bridge.told.discard(conversation_id)
		bridge.core.forget(conversation_id)
		PEER.send(to_face.MakeChild(conversation=entry))
		return
	if not (child_id := job_of(conversation_id)) or (entry and not entry.child):
		return

	match message:
		case to_runner.ChildPrompt(text=text, images=images):
			typed = with_pictures(text, images_of(images))
			if entry and not sisters.account_of(conversation_id, bridge.core.pool):
				# Its job is gone, as a restart of the PC may leave it: it starts again on its session, then takes the message
				PEER.send(to_face.MakeChild(conversation=entry, text=typed))
			else:
				PEER.send(to_face.TellChild(id=child_id, text=typed))
		case to_runner.Verdict(request=request, allowed=allowed, answers=answers):
			PEER.send(to_face.AnswerChild(id=child_id, request=request, allowed=allowed, answers=answers))
		case to_runner.Promote():
			PEER.send(to_face.ReleaseChild(id=child_id))
		case to_runner.Stop():
			PEER.send(to_face.PressChild(id=child_id, key=terminal.ESCAPE))
		case to_runner.Background():
			PEER.send(to_face.PressChild(id=child_id, key=terminal.BACKGROUND))
		case to_runner.Model(model=model, effort=effort, autocompact=window, account=account):
			if model or effort or window or account:
				PEER.send(to_face.RestartChild(id=child_id, model=model, effort=effort, window=window, account=account))
		case to_runner.Context():
			known = bridge.child_sessions.get(conversation_id)
			bridge.teller.opened(conversation_id, known, lambda told: bridge.link.tell(conversation_id, told))
		case _:
			assert_never(message)


def promote(bridge: HubBridge, conversation_id: str) -> None:
	""" Makes a sister session whose process ended one of the PC's conversations, resumed on the account that holds it. """
	bridge.child_sessions.pop(conversation_id, None)
	if conversation := bridge.taken(conversation_id):
		conversation.account = bridge.teller.accounts.get(conversation_id) or bridge.core.pool.holder_of(conversation.session).name
		bridge.core.registry.save()
		bridge.adopt(conversation)
		bridge.on_session(conversation)

