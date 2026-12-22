""" What a session resumes and which of its prompts already came from the hub. """
from clairechan.app.sessions.session import Session
from clairechan.claude_code import resume


# Functions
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

