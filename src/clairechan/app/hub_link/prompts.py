""" What a prompt of the hub changes of its conversation, what its session resumes, and which prompts already came from the hub. """
# Imports
from typing import TYPE_CHECKING

from clairechan.app.sessions.session import Session
from clairechan.claude_code import Choice, resume
from clairechan.conversations.registry import Conversation
from clairechan.hub_protocol import to_runner

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import Core, HubBridge


# Functions
def on_choice(bridge: HubBridge, conversation: Conversation, message: to_runner.Model) -> None:
	""" Keeps what the user picked for the conversation, whose session on another account is told its history unless it resumes it. """
	choose(bridge.core, conversation, message)
	if message.account:
		bridge.core.pool.pick(conversation.id, message.account)
		bridge.told.discard(conversation.id)


def choose(core: Core, conversation: Conversation, message: to_runner.Picked, account: str = "") -> None:
	""" Keeps the model, effort and account the hub names, which a session started with others takes once it runs nothing.
	An account at its limits is left out: the prompt was sent before the conversation moved away from it. """
	choice = Choice.offered(message.model, message.effort, message.reviewer, message.autocompact)
	if choice != conversation.choice:
		conversation.choice = choice
		core.registry.save()
	if account not in ("", conversation.account) and core.pool.room(account) > 0:
		core.pool.picked[conversation.id] = account


def took_sent(sent: list[str], prompt: str) -> bool:
	""" Whether the prompt that starts a turn is one of those the hub sent, then forgotten: the longest of them it starts with,
	as the remote control mode types a prompt's pictures after it. A picture sent alone has an empty text, which still counts.

	>>> sent = ["", "Et ça ?"]
	>>> took_sent(sent, "Et ça ? (pictures: C:/captures/pasted-1.png)"), sent
	(True, [''])
	>>> took_sent(sent, ""), sent
	(True, [])
	>>> took_sent(sent, "Lance les tests.")
	False
	>>> took_sent(["Ajoute :\\r\\n\\tun prestige"], "Ajoute :\\n    un prestige")
	True
	"""
	if (found := max((text for text in sent if echoes(prompt, text)), key=len, default=None)) is None:
		return False
	sent.remove(found)
	return True


def echoes(prompt: str, sent: str) -> bool:
	""" Whether the prompt Claude Code gives back starts with the text sent to it, whose tabs and line ends it rewrites. """
	return " ".join(prompt.split()).startswith(" ".join(sent.split()))


def resumes(session: Session) -> bool:
	""" Whether the session resumes its conversation, as `Session.resume` decides, so that it needs no history of it. """
	conversation = session.conversation
	if session.account.engine == "codex":
		return bool(conversation.session)
	return bool(resume.resumed(conversation.session, conversation.id, session.account.projects))

