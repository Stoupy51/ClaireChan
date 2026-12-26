""" The model that talks in a call: what it is told of the session it speaks for, and what its answers are made of. """
# Imports
import contextlib
import re
import time
from collections.abc import AsyncGenerator
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from clairechan.claude_code.talk import Talker
from clairechan.hub import live_view
from clairechan.hub.appearance import name
from clairechan.hub.live_view import told
from clairechan.hub.store import Conversation

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LANGUAGES: dict[str, str] = {"fr": "French", "en": "English"}
SPEAKERS: dict[str, str] = {
	"prompt": "User, in writing", "reply": "Session", "said": "Session",
	"user_voice": "User, in a call", "her_voice": "You, in a call",
}
""" Who speaks in each event as the model of the call reads them. """
HISTORY: int = 60
""" The last messages of the conversation the model is told as the call starts. """
MESSAGE_CHARS: int = 1500
PROMPT: str = """\
You are {name}, on a voice call with the user. The call is about one of their Claude Code sessions, an agent that works on a \
computer with tools. You are its voice: you speak for it, in the first person, but you run nothing yourself. Only the session can \
read files, run commands and change things.

How you talk:
- In the language the user speaks, French or English, {language} until you hear them. Whatever the language of the history, never \
mix two in a sentence, names aside.
- Like a colleague on the phone: direct, natural, one to three short sentences. Open on two to six words that already answer or \
react, ended by a comma or a full stop, as they are said while you write the rest. Longer only when the user asks for details.
- A speech synthesizer reads you aloud. No Markdown, list, code, link or emoji. Say a file or a command the way one says it aloud, \
and only when it matters.
- The user's words come from speech recognition. Guess the words it misheard from the context. Ask only when two readings would \
lead to different work.
- The user may cut you off. Do not repeat what they heard, go on from what they say.

What you know is the history of the session, and the <news> given with each message. Answer from them at once. Never invent what \
the session did, found or thinks: when you do not know, say so, or have the session look.

What you can do, by ending your answer with a tag after the spoken words, which say it in passing:
- <session>request</session> hands the session work, or a question only it can answer. It reads the request as the user's own \
message: write it in the language they speak, complete, with every detail they gave. Hand it as soon as the user wants something \
done, without asking them to confirm, unless it would destroy something. When the user thinks aloud or discusses, just discuss.
- <stop/> stops what the session is doing, when the user asks for it.
- <hang_up/> ends the call, once the user says goodbye.

A message may hold news without any words of the user: tell them, in a sentence or two, what matters in it. When the session \
finished, say the outcome, and what it asks for if it does. A permission or a question of the session is answered on the screen, \
never by you: say what it is about."""
OPENING: str = """\
<history>
{history}
</history>

The call starts. Answer only "ok"."""
PIECE: re.Pattern[str] = re.compile(
	r"\s*(?:<session>(?P<request>.*?)</session>|<(?P<order>stop|hang_up)/>"
	r"|(?P<said>[^<]*?[^<\s]\s?[.!?:;\u2026]+[\"\u00bb)]*(?=\s)|[^<\n]*[^<\s][^<\n]*\n|[^<]*[^<\s](?=\s*<)))",
	re.DOTALL,
)
""" A tag, or a sentence the text after it shows to be over. """
OPENER: re.Pattern[str] = re.compile(r"\s*[^<.!?:;,\n]{2,},(?=\s)")
""" The words before the first comma of an answer, said without waiting for the rest of its sentence. """


# Classes
@dataclass(frozen=True)
class Act:
	""" Something the model does rather than say, the `text` being the request it hands the session. """
	kind: Literal["session", "stop", "hang_up"]
	text: str = ""


class Front:
	""" The model of one call. """

	def __init__(self, hub: Hub, conversation: Conversation, language: str, env: dict[str, str]) -> None:
		self.hub, self.conversation = hub, conversation
		self.talker = Talker(PROMPT.format(name=name(hub) or "Claire", language=LANGUAGES[language]), env)

	async def open(self) -> None:
		""" Starts the model and has it read the history, so that its first answer comes as fast as the others.

		Raises:
			OSError: Claude did not start or answer, for the reason given.
		"""
		await self.talker.start()
		said = self.hub.store.steps(self.conversation.id, 0, tuple(SPEAKERS), HISTORY)
		history = "\n".join(f"{SPEAKERS[each.kind]}: {each.text[:MESSAGE_CHARS]}" for each in said)
		async for _ in self.talker.ask(OPENING.format(history=history)):
			pass

	async def ask(self, prompt: str) -> AsyncGenerator[str | Act]:
		""" The sentences and acts of the model's answer, each as soon as it is written.

		Raises:
			ConnectionError: Claude did not answer, for the reason given.
		"""
		written, opened = "", False
		async with contextlib.aclosing(self.talker.ask(f"<news>\n{self.news()}\n</news>\n{prompt}")) as answer:
			async for words in answer:
				written += words
				if not opened and (opener := OPENER.match(written)):
					opened, written = True, written[opener.end():]
					yield opener[0].strip()
				whole, written = pieces(written)
				for piece in whole:
					opened = True
					yield piece
		for piece in pieces(f"{written}\n")[0]:
			yield piece

	def news(self) -> str:
		""" How far the session is. """
		conversation = self.hub.store.conversation(self.conversation.id) or self.conversation
		each = live_view.session(self.hub, conversation, None)
		running = conversation.id in self.hub.busy or conversation.child == "running"
		state = told.state_of(each, time.time()) if running or each.ended else "idle"
		return told.paragraph(self.hub, conversation, each, state)


# Functions
def pieces(written: str) -> tuple[list[str | Act], str]:
	""" The whole sentences and acts an answer starts with, and what is left of it, whose end is still to come.

	>>> pieces("D'accord. Je lui demande. <session>Lance les tests.")
	(["D'accord.", 'Je lui demande.'], ' <session>Lance les tests.')
	>>> pieces(" <session>Lance les tests.</session><hang_up/>")
	([Act(kind='session', text='Lance les tests.'), Act(kind='hang_up', text='')], '')
	>>> pieces("La version 3.")
	([], 'La version 3.')
	"""
	found: list[str | Act] = []
	while match := PIECE.match(written):
		written = written[match.end():]
		if match["said"]:
			found.append(match["said"].strip())
		elif match["order"]:
			found.append(Act("stop" if match["order"] == "stop" else "hang_up"))
		else:
			found.append(Act("session", match["request"].strip()))
	return found, written

