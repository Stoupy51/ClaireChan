""" One call: who speaks, when an answer is prepared, said or cut off, and what is left of it in the history. """
# Imports
import asyncio
import contextlib
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

import msgspec
from fastapi import WebSocket

from clairechan.hub import clients, from_client, to_client
from clairechan.hub.calls.front import Act, Front
from clairechan.hub.calls.hearing import Hears, echoes, patience, takes_the_floor
from clairechan.hub.calls.mouth import Sound, language_of
from clairechan.hub.calls.to_caller import Duck, Failed, Heard, Hush, Ready, Said, ToCaller
from clairechan.hub.ears import BYTES_S, Transcriber, Words, samples_of
from clairechan.hub.store import Conversation

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
DRAFT_S: float = 0.2
""" The silence after which the words are written, then an answer prepared, which is dropped when the user goes on. """
BARGE_S: float = 0.3
""" How long a voice lasts before it is checked for words that cut her off. """
NEWS_S: float = 1.0
""" The silence after which she tells by herself what the session did. """
TAIL_S: float = 0.4
""" How late her voice may leave the phone, and come back through its microphone. """
LEAD_BYTES: int = BYTES_S // 2
""" The sound kept from before a voice is found, which holds the start of its first word. """
NEWS_CHARS: int = 6000
HAPPENED: dict[str, str] = {
	"reply": "The session finished and wrote: ", "failed": "The session failed: ", "died": "The session stopped.",
	"asked": "The session waits for an answer of the user, on the screen.",
}
""" The events she tells the user by herself, as the model reads them before their text. """
SILENT: str = "The user says nothing: tell them what happened."
UNFINISHED: str = "The user had not finished: their next message replaces the last one."
CUT: str = "The user cut you off. Of your last answer, they heard only: "
UNDONE: str = "None of its tags was carried out: write again the one that still holds."
GREETINGS: dict[str, str] = {"fr": "Oui, je t'écoute.", "en": "Hi, I'm listening."}
APOLOGIES: dict[str, str] = {"fr": "Je n'arrive pas à te répondre, regarde l'écran.", "en": "I can't answer, look at the screen."}


# Classes
@dataclass(frozen=True)
class Phone:
	""" What the calls need besides the ears of the hub. """
	env: dict[str, str]
	""" The environment of `claude`, on the account that answers. """
	say: Callable[[str, str], Sound]
	""" Says a line in a language. """
	detector: Callable[[], Hears]
	""" What tells the user's voice in a new call. """


@dataclass(frozen=True)
class Line:
	""" A line she says, played from `start` to `end`, in `time.monotonic` seconds. """
	text: str
	start: float
	end: float


class Call:
	""" One call, on the hub's loop, which alone touches it. """

	def __init__(
		self, hub: Hub, conversation: Conversation, socket: WebSocket, language: str, ears: Transcriber, phone: Phone,
	) -> None:
		self.hub, self.conversation, self.socket = hub, conversation, socket
		self.ears, self.phone, self.hears = ears, phone, phone.detector()
		last = hub.store.steps(conversation.id, 0, ("prompt", "user_voice"), 5)
		self.language = language_of(" ".join(each.text for each in last), language)
		""" That of the last words that told one, the user's or hers, `language` being only the page's. """
		self.front = Front(hub, conversation, self.language, phone.env)
		self.opening = asyncio.create_task(self.front.open())
		self.began = time.time()

		self.words = Words(ears)
		self.voiced = 0.0
		""" The seconds of voice in `words`. """
		self.checked = 0.0
		""" Those it had when it was last checked for words. """
		self.silence = 0.0
		""" The seconds since the user last spoke. """
		self.hearing: asyncio.Task[None] | None = None
		self.draft = ""
		""" What the user said when they paused, until they are known to be done. """

		self.turn: asyncio.Task[None] | None = None
		""" Her answer, until its last line was played. """
		self.meant = asyncio.Event()
		""" Set once her answer may be said, the user being done. """
		self.lines: list[Line] = []
		""" The lines of her answer already sent. """
		self.acted = False
		""" Whether something her answer asks for was carried out. """
		self.happened: list[str] = []
		""" What the session did that the model was not told yet. """
		self.note = ""
		""" What became of the model's last answer, which it is told with the user's next words. """

	async def run(self, *, resumed: bool) -> None:
		""" Talks until the client leaves, without a greeting when it only lost its connection. """
		if not resumed:
			self.turn = asyncio.create_task(self.say(GREETINGS[self.language], self.at_once()))
		await self.tell(Ready())
		while (message := await self.socket.receive())["type"] != "websocket.disconnect":
			if chunk := message.get("bytes"):
				self.listen(chunk)
				await self.go_on()

	def listen(self, chunk: bytes) -> None:
		self.words.sound += chunk
		if self.hears(samples_of(chunk), over_her=time.monotonic() < self.played() + TAIL_S):
			self.voiced, self.silence = self.voiced + len(chunk) / BYTES_S, 0.0
			if self.draft:
				self.drop_draft()
		else:
			self.silence += len(chunk) / BYTES_S
		if not self.voiced:
			del self.words.sound[:-LEAD_BYTES]

	async def go_on(self) -> None:
		""" Does what it is time for, now that a moment more was heard. """
		if self.hearing:
			return
		if self.draft:
			if self.silence >= patience(self.draft):
				await self.commit()
			return

		cuts_in = self.turn and self.voiced - self.checked >= BARGE_S
		if self.voiced and (cuts_in or self.silence >= DRAFT_S):
			self.hearing = asyncio.create_task(self.understand())
		elif self.turn and self.turn.done() and time.monotonic() >= self.played() + TAIL_S:
			await self.end_answer()
		elif self.happened and not self.turn and self.silence >= NEWS_S:
			self.turn = asyncio.create_task(self.answer(SILENT, self.at_once()))

	async def understand(self) -> None:
		""" Writes what the user said so far: words silence her, and are answered when the user paused after them. """
		self.checked = voiced = self.voiced
		paused = self.silence >= DRAFT_S
		left_s = self.played() - time.monotonic()
		over_her = left_s > 0
		try:
			if over_her:
				await self.tell(Duck(on=True))
			text = await self.words.text()
			if not takes_the_floor(text, left_s) or (over_her and echoes(text, " ".join(line.text for line in self.lines))):
				if text or self.voiced == voiced:
					self.forget_words()
				return

			await self.cut()
			if self.voiced == voiced:
				self.draft, self.meant, self.language = text, asyncio.Event(), language_of(text, self.language)
				self.turn = asyncio.create_task(self.answer(f"The user says: {text}", self.meant))
				await self.tell(Heard(text))
			elif paused:
				self.words.paused()
		finally:
			if over_her:
				await self.tell(Duck(on=False))
			self.hearing = None

	async def commit(self) -> None:
		""" The user is done: their words join the history, and the answer to them may be said. """
		text, self.draft = self.draft, ""
		self.forget_words()
		self.meant.set()
		await self.keep("user_voice", {"text": text})

	def drop_draft(self) -> None:
		""" The user goes on: what was prepared answers only the start of what they say. """
		if self.turn:
			self.turn.cancel()
		self.turn, self.draft, self.note = None, "", UNFINISHED
		self.words.paused()

	def forget_words(self) -> None:
		lead = self.words.sound[-LEAD_BYTES:]
		self.words = Words(self.ears)
		self.words.sound += lead
		self.voiced = self.checked = 0.0

	def at_once(self) -> asyncio.Event:
		""" The `meant` of an answer to nothing the user said. """
		self.meant = asyncio.Event()
		self.meant.set()
		return self.meant

	async def answer(self, prompt: str, meant: asyncio.Event) -> None:
		""" Says and does what the model answers, once it is `meant`. """
		try:
			await asyncio.shield(self.opening)
			told = "\n".join(filter(None, (*self.happened, self.note, prompt)))
			self.happened, self.note, self.acted = [], "", False
			async with contextlib.aclosing(self.front.ask(told)) as pieces:
				async for piece in pieces:
					if isinstance(piece, Act):
						await meant.wait()
						await self.act(piece)
					else:
						await self.say(piece, meant)
		except OSError as error:
			self.opening = asyncio.create_task(self.front.open())
			await self.tell(Failed(str(error)))
			await self.say(APOLOGIES[self.language], meant)

	async def say(self, text: str, meant: asyncio.Event) -> None:
		self.language = language_of(text, self.language)
		sound = await asyncio.to_thread(self.phone.say, text, self.language)
		await meant.wait()
		start = max(time.monotonic(), self.played())
		self.lines.append(Line(text, start, start + sound.lasts))
		await self.tell(Said(text, sound.rate))
		with contextlib.suppress(*clients.SOCKET_ERRORS):
			await self.socket.send_bytes(sound.samples)

	async def act(self, act: Act) -> None:
		self.acted = True
		match act.kind:
			case "session":
				prompt = from_client.Prompt(conversation=self.conversation.id, text=act.text)
				# The user may cut her off while the request leaves
				await asyncio.shield(clients.on_message(self.hub, self.socket, prompt))
			case "stop":
				await clients.on_message(self.hub, self.socket, from_client.Stop(conversation=self.conversation.id))
			case "hang_up":
				await asyncio.sleep(self.played() - time.monotonic())
				await self.socket.close()

	async def cut(self) -> None:
		""" Has her stop talking, the model told with its next message what the user heard. """
		if not self.turn:
			return
		if self.turn.cancel() or time.monotonic() < self.played():
			self.note = f"{CUT}{heard_by(time.monotonic(), self.lines) or 'nothing'}\n{'' if self.acted else UNDONE}"
			await self.tell(Hush())
		await self.end_answer()

	async def end_answer(self) -> None:
		""" Leaves in the history what the user heard of her answer. """
		heard, self.lines, self.turn = heard_by(time.monotonic(), self.lines), [], None
		if heard:
			await self.keep("her_voice", {"text": heard})

	def played(self) -> float:
		""" When her last line ends, 0 when she says nothing. """
		return self.lines[-1].end if self.lines else 0.0

	def on_event(self, event: to_client.Fields) -> None:
		""" Follows what happens in the conversation, which she tells the user once the line is quiet. """
		if happened := HAPPENED.get(str(event["kind"])):
			self.happened.append(f"{happened}{event.get('text', '')}"[:NEWS_CHARS])

	async def keep(self, kind: Literal["user_voice", "her_voice", "call_ended"], fields: to_client.Fields) -> None:
		number = self.hub.store.add_event(self.conversation.id, kind, fields)
		await self.hub.broadcast(to_client.frame(self.conversation.id, kind, {"id": number, "at": time.time()} | fields))

	async def tell(self, message: ToCaller) -> None:
		with contextlib.suppress(*clients.SOCKET_ERRORS):
			await self.socket.send_text(msgspec.json.encode(message).decode())

	async def end(self) -> None:
		tasks = [task for task in (self.opening, self.hearing, self.turn) if task]
		for task in tasks:
			task.cancel()
		await asyncio.gather(*tasks, return_exceptions=True)
		await self.front.talker.close()
		await self.end_answer()
		await self.keep("call_ended", {"seconds": round(time.time() - self.began)})


# Functions
def heard_by(now: float, lines: list[Line]) -> str:
	""" The words of these lines played by then.

	>>> lines = [Line("C'est bon.", 0, 1), Line("Les tests passent tous.", 1, 3)]
	>>> heard_by(2, lines), heard_by(3, lines), heard_by(0, lines)
	("C'est bon. Les tests...", "C'est bon. Les tests passent tous.", '')
	"""
	heard: list[str] = []
	for line in lines:
		words = line.text.split()
		played = max(0, int(len(words) * (now - line.start) / (line.end - line.start)))
		heard += words[:played]
		if played < len(words):
			return f"{' '.join(heard)}..." if heard else ""
	return " ".join(heard)

