""" Her conversations: each a Claude Code session she resumes and names, one of them the one her voice talks to. """
# Imports
import difflib
import logging
import re
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path

import msgspec
import stouputils as stp

from clairechan.claude_code import HOME, SESSION_ID, Choice, transcripts
from clairechan.conversations.accounts import DEFAULT, Account
from clairechan.i18n import tr
from clairechan.paths import APP_DATA

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
FILE: Path = APP_DATA / "conversations.json"
""" The conversations, newest first, and the `focused` one. """
TITLE_CHARS: int = 48
""" The most a title taken from a first prompt keeps. """
HUB_SHOWN: int = 15
""" How many of the hub's conversations a listing names, the most recent ones. """
MATCH_CUTOFF: float = 0.5
""" How close a spoken name must be to a title to pick it, as `difflib` scores them from 0 to 1. """


# Classes
# Changes as its turns start and end and as the app names it and starts its session
@dataclass
class Conversation:
	id: str
	""" Its own name for the app, also the session id Claude Code started it with. """
	title: str = ""
	session: str = ""
	""" The session Claude Code resumes it from, known once a hook reports it. """
	account: str = DEFAULT
	picked: str = ""
	""" The account the user picked for it, which its sessions start on until that account refuses a turn. """
	updated: float = 0.0
	""" When it last started or ended a turn, in seconds since the epoch. """
	cwd: str = ""
	""" The folder its session works in, such as the project of a session started in a terminal, empty for her own. """
	model: str = ""
	effort: str = ""
	""" Both as picked on the hub, empty for the model of the config and the effort of Claude Code's settings. """
	reviewer: str = ""
	autocompact: int = 0
	pending: str = ""
	""" What its session still expects once its turn ended, and loses when it closes: `prompts` it scheduled for itself,
	which Claude Code restores when it resumes, or `tasks` in the background. """
	unanswered: list[str] = field(default_factory=list[str])
	""" The prompts of its running turn, which `CutTurns` tells it again when that turn is cut. """
	parent: str = ""
	""" The conversation that started this sister, whose tools stay restricted to the child role. """

	@property
	def choice(self) -> Choice:
		return Choice(self.model, self.effort, self.reviewer, self.autocompact)

	@choice.setter
	def choice(self, choice: Choice) -> None:
		self.model, self.effort, self.reviewer, self.autocompact = choice.model, choice.effort, choice.reviewer, choice.autocompact

	@property
	def next_account(self) -> str:
		""" The account its next session starts on, unless it is one the user did not pick and it nears its limits. """
		return self.picked or self.account

	@property
	def blank(self) -> bool:
		""" Whether it never ran a turn nor got a name, as her voice talks to once detached from every conversation.
		Codex names the session of one kept ready before any turn, which alone sets `updated`.

		>>> Conversation("c1", session="th1").blank, Conversation("c1", session="th1", updated=5.0).blank
		(True, False)
		"""
		return not self.title and not (self.session and self.updated)


class Saved(msgspec.Struct, frozen=True):
	""" What `FILE` holds. A key it does not know, which a newer version wrote, is left out. """
	focused: str
	conversations: list[Conversation]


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
			saved = msgspec.json.decode(self.file.read_bytes(), type=Saved)
		except (OSError, msgspec.DecodeError):
			broken = self.file.with_suffix(".broken")
			LOG.exception("Cannot read %s, kept aside as %s: starting with a new conversation", self.file, broken.name)
			self.file.replace(broken)
			return
		self.conversations, self.focused = saved.conversations, saved.focused

	def save(self) -> None:
		with stp.super_open(self.file, "wb") as file:
			file.write(msgspec.json.encode(Saved(self.focused, self.conversations)))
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

	def detach(self) -> Conversation:
		""" A blank conversation her voice talks to from now on, so that her next request starts a new one. """
		current = self.current()
		return current if current.blank else self.add()

	def adopt(self, conversation_id: str, title: str = "", session: str = "", cwd: str = "", account: str = "") -> Conversation:
		""" A conversation the hub sent from another device, kept under its id, without taking her voice from the current one. """
		if conversation := self.get(conversation_id):
			return conversation
		conversation = Conversation(conversation_id, title.strip(), session, account or DEFAULT, updated=time.time(), cwd=cwd)
		self.conversations.insert(0, conversation)
		self.save()
		return conversation

	def move(self, conversation: Conversation, previous: Account, account: Account) -> None:
		""" Has the conversation go on with another account, its transcript copied to that account's folder. """
		LOG.info("Conversation %s moves from the account %s to %s", conversation.id[:8], previous.name, account.name)
		if previous.engine == account.engine == "claude":
			transcripts.carry(conversation.session, previous.projects, account.projects)
		else:
			conversation.session = ""
		conversation.account = account.name
		self.save()

	def remove(self, conversation_id: str) -> bool:
		""" Forgets a conversation, and says whether her voice talked to it: it then talks to the last one used, or a new one. """
		self.conversations = [conversation for conversation in self.conversations if conversation.id != conversation_id]
		if self.focused != conversation_id:
			self.save()
			return False
		if self.conversations:
			self.focus(self.conversations[0])
		else:
			self.add()
		return True

	def focus(self, conversation: Conversation) -> None:
		self.focused = conversation.id
		self.save()

	def expect(self, conversation: Conversation, pending: str) -> None:
		if pending != conversation.pending:
			conversation.pending = pending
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
def pick(spoken: str, titles: list[str], offset: int = 0) -> int | None:
	""" The index among `titles` of what a spoken name means: its number in a listing that numbers them from `offset` + 1,
	or the title that holds it, or the closest one.

	>>> titles = ["la météo", "les tests de l'appli", ""]
	>>> pick("3", titles, offset=1), pick("Les Tests", titles), pick("les testes de l'appli", titles), pick("cuisine", titles)
	(1, 1, 1, None)
	"""
	spoken = spoken.strip(" .!?").casefold()
	if spoken.isdigit():
		number = int(spoken) - offset
		return number - 1 if 0 < number <= len(titles) else None
	folded = [title.casefold() for title in titles]
	if contained := [index for index, title in enumerate(folded) if title and spoken and (spoken in title or title in spoken)]:
		return min(contained, key=lambda index: len(folded[index]))
	closest = difflib.get_close_matches(spoken, [title for title in folded if title], n=1, cutoff=MATCH_CUTOFF)
	return folded.index(closest[0]) if closest else None


def full_listing(registry: Registry, others: list[str]) -> str:
	""" Her conversations, then those of the hub that are not hers, numbered on from hers, the most recent ones only. """
	if not others:
		return registry.listing()
	here = len(registry.conversations)
	lines = [
		f"{here + number}. {title or tr('New conversation', 'Nouvelle conversation')}"
		for number, title in enumerate(others[:HUB_SHOWN], start=1)
	]
	more = [tr(f"And {len(others) - HUB_SHOWN} more.", f"Et {len(others) - HUB_SHOWN} autres.")] if len(others) > HUB_SHOWN else []
	total = tr(
		f"{here + len(others)} conversations: {here} here, {len(others)} on the hub.",
		f"{here + len(others)} conversations : {here} ici, {len(others)} sur le hub.",
	)
	return "\n".join([total, registry.listing(), tr("On the hub:", "Sur le hub :"), *lines, *more])


def name(conversation: Conversation) -> str:
	return conversation.title or tr("New conversation", "Nouvelle conversation")


def names_by_session() -> dict[str, str]:
	""" The names of the conversations of `FILE` by their session, read without changing the file, as the face does. """
	try:
		saved = msgspec.json.decode(FILE.read_bytes(), type=Saved)
	except (OSError, msgspec.DecodeError):
		return {}
	return {conversation.session: name(conversation) for conversation in saved.conversations if conversation.session}


def folder_of(cwd: str) -> Path:
	""" The folder a conversation works in: the one it was started in when this machine has it, her own otherwise. """
	return Path(cwd) if cwd and Path(cwd).is_dir() else HOME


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

