""" Which session a Claude Code started for a conversation resumes. """
# Imports
import uuid
from pathlib import Path

from clairechan.claude_code import transcripts


# Functions
def resumed(session: str, conversation: str, projects: Path) -> str:
	""" The session Claude Code resumes for a conversation on an account, empty when it starts a new one.

	The session named is resumed when its transcript is found in `projects`. With none named, the conversation's own id is,
	when it ran here before. A session named elsewhere leaves the transcript the conversation's id has here stale.

	Args:
		session:      The session named for the conversation, empty when none is.
		conversation: The conversation's id, which is also the id of the session this machine starts for it.
		projects:     The account's folder of transcripts.
	"""
	if session and transcripts.sessions(session, projects):
		return session
	if not session and transcripts.sessions(conversation, projects):
		return conversation
	return ""


def pick(session: str, conversation: str, projects: Path) -> list[str]:
	""" The options that have Claude Code resume a conversation on an account, as `resumed` decides, or start it.

	A new session takes the conversation's id, unless a stale transcript here holds that id: it then has one of its own. """
	if found := resumed(session, conversation, projects):
		return ["--resume", found]
	return ["--session-id", str(uuid.uuid4()) if transcripts.sessions(conversation, projects) else conversation]

