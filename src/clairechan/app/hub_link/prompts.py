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
	if message.account:
		bridge.core.pool.pick(message.account, conversation.id)
		bridge.told.discard(conversation.id)
	choose(bridge.core, conversation, message, picked="" if message.release else message.account or None)


def follow(core: Core, conversation: Conversation, message: to_runner.Prompt | to_runner.Listed) -> None:
	""" Keeps what the hub names for the conversation, its account too unless that one just refused a turn or is full here:
	the hub named it before the conversation moved away from it. """
	pool, account = core.pool, message.account
	if message.account_picked and pool.refused.get(conversation.id) != account:
		choose(core, conversation, message, picked=account)
		return

	# The user let go of the account while this machine was out of reach
	choose(core, conversation, message, picked="" if conversation.picked == account else None)
	live = core.sessions.get(conversation.id)
	if not message.session or account in (conversation.account, conversation.picked) or (live and live.occupied):
		return
	if pool.choose(account).name == account:
		core.registry.move(conversation, pool.find(conversation.account), pool.find(account))


def choose(
	core: Core, conversation: Conversation, message: to_runner.Prompt | to_runner.Model | to_runner.Listed, picked: str | None = None,
) -> None:
	""" Keeps the model, effort and account picked, which a session started with others takes once it runs nothing.
	`picked` is empty to let go of the account held, None to leave it as it is. """
	choice = Choice.offered(message.model, message.effort, message.reviewer, message.autocompact)
	held = conversation.picked if picked is None else picked
	if (choice, held) != (conversation.choice, conversation.picked):
		conversation.choice, conversation.picked = choice, held
		core.registry.save()


def stop(bridge: HubBridge, conversation: Conversation) -> None:
	""" Stops a conversation's turn, and drops what was held for it.
	One the hub still thinks runs, though it ended without telling it, is ended there at once. """
	bridge.held.pop(conversation.id, None)
	session = bridge.core.sessions.get(conversation.id)
	if session and session.occupied:
		session.stop()
	else:
		bridge.on_stopped(conversation)


def unqueue(bridge: HubBridge, conversation: Conversation, key: int) -> None:
	""" Drops the prompt held under a number for the conversation's turn, as the user cancelled it. """
	held = bridge.held.get(conversation.id, [])
	bridge.held[conversation.id] = [(number, text) for number, text in held if number != key]
	for text in (text for number, text in held if number == key):
		bridge.core.cut.withdrawn(conversation, text)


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

