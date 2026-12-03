""" Her conversations: each a Claude Code session she resumes and names, one of them the one her voice talks to. """
# Imports
import difflib
import json
import logging
import re
import time
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path

from clairechan.agents.accounts import DEFAULT
from clairechan.claude_code import SESSION_ID
from clairechan.config import APP_DATA
from clairechan.i18n import tr

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
FILE: Path = APP_DATA / "conversations.json"
""" The conversations, newest first, and the `focused` one. """
TITLE_CHARS: int = 48
""" The most a title taken from a first prompt keeps. """
MATCH_CUTOFF: float = 0.5
""" How close a spoken name must be to a title to pick it, as `difflib` scores them from 0 to 1. """


# Classes
@dataclass
class Conversation:
	id: str
	""" Its own name for the app, also the session id Claude Code started it with. """
	title: str = ""
	session: str = ""
	""" The session Claude Code resumes it from, known once a hook reports it. """
	account: str = DEFAULT
	updated: float = 0.0
	""" When it last started or ended a turn, in seconds since the epoch. """


class Registry:
	""" The conversations, kept in `FILE` across restarts of the app. """

	def __init__(self, file: Path = FILE, session_id: Path = SESSION_ID) -> None:
		self.file, self.session_id = file, session_id
		self.conversations: list[Conversation] = []
		self.focused = ""
		if file.exists():
			self.load()
		elif session_id.exists():
			# The single conversation of an app from before the registry
			resumed = session_id.read_text(encoding="utf-8")
			self.conversations = [Conversation(resumed, session=resumed, updated=time.time())]
			self.focused = resumed
		if not self.get(self.focused):
			self.add()

	def load(self) -> None:
		""" Reads the conversations of the file. One that cannot be read is kept aside, as `.broken`, and the app starts anew. """
		try:
			saved = json.loads(self.file.read_text(encoding="utf-8"))
			self.conversations = [Conversation(**entry) for entry in saved["conversations"]]
			self.focused = str(saved["focused"])
		except (OSError, ValueError, KeyError, TypeError):
			broken = self.file.with_suffix(".broken")
			LOG.exception("Cannot read %s, kept aside as %s: starting with a new conversation", self.file, broken.name)
			self.file.replace(broken)
			self.conversations, self.focused = [], ""

	def save(self) -> None:
		saved = {"focused": self.focused, "conversations": [asdict(conversation) for conversation in self.conversations]}
		self.file.write_text(json.dumps(saved, ensure_ascii=False, indent="\t"), encoding="utf-8")
		session = self.current().session
		if session:
			self.session_id.write_text(session, encoding="utf-8")
		else:
			self.session_id.unlink(missing_ok=True)

	def get(self, conversation_id: str) -> Conversation | None:
		return next((conversation for conversation in self.conversations if conversation.id == conversation_id), None)

	def current(self) -> Conversation:
		""" The conversation her voice talks to. """
		return next(conversation for conversation in self.conversations if conversation.id == self.focused)

	def add(self, title: str = "") -> Conversation:
		""" A new conversation, which her voice talks to from now on. """
		conversation = Conversation(str(uuid.uuid4()), title=title.strip(), updated=time.time())
		self.conversations.insert(0, conversation)
		self.focus(conversation)
		return conversation

	def focus(self, conversation: Conversation) -> None:
		self.focused = conversation.id
		self.save()

	def touch(self, conversation: Conversation) -> None:
		""" Moves the conversation first, as the last one used. """
		conversation.updated = time.time()
		self.conversations.sort(key=lambda each: each.updated, reverse=True)
		self.save()

	def find(self, name: str) -> Conversation | None:
		""" The conversation a spoken name means: its number in `listing`, or the title closest to it. """
		index = pick(name, [conversation.title for conversation in self.conversations])
		return None if index is None else self.conversations[index]

	def listing(self) -> str:
		""" The conversations, numbered newest first, the one her voice talks to marked. """
		lines = [
			f"{number}. {name(conversation)}" + (tr(" (current)", " (actuelle)") if conversation.id == self.focused else "")
			for number, conversation in enumerate(self.conversations, start=1)
		]
		return "\n".join(lines)


# Functions
def pick(spoken: str, titles: list[str]) -> int | None:
	""" The index among `titles` of what a spoken name means: its number in a listing that numbers them from 1,
	or the title that holds it, or the closest one.

	>>> titles = ["la météo", "les tests de l'appli", ""]
	>>> pick("2", titles), pick("Les Tests", titles), pick("les testes de l'appli", titles), pick("cuisine", titles)
	(1, 1, 1, None)
	"""
	spoken = spoken.strip(" .!?").casefold()
	if spoken.isdigit():
		number = int(spoken)
		return number - 1 if 0 < number <= len(titles) else None
	folded = [title.casefold() for title in titles]
	if contained := [index for index, title in enumerate(folded) if title and spoken and (spoken in title or title in spoken)]:
		return min(contained, key=lambda index: len(folded[index]))
	closest = difflib.get_close_matches(spoken, [title for title in folded if title], n=1, cutoff=MATCH_CUTOFF)
	return folded.index(closest[0]) if closest else None


def name(conversation: Conversation) -> str:
	return conversation.title or tr("New conversation", "Nouvelle conversation")


def title_of(prompt: str) -> str:
	""" A title for a conversation, from its first prompt: its first words, cut at a word.

	>>> title_of("Regarde pourquoi les tests de l'application échouent depuis ce matin, puis corrige-les.")
	"Regarde pourquoi les tests de l'application"
	>>> title_of("Quelle heure est-il ?")
	'Quelle heure est-il'
	"""
	words = re.sub(r"\s+", " ", prompt).strip(" .!?,;:")
	if len(words) <= TITLE_CHARS:
		return words
	return words[:TITLE_CHARS].rsplit(" ", 1)[0].rstrip(" ,;:")

