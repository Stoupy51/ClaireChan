""" The messages the sessions sent one another, read from the conversations' histories: the calls that sent one
and the prompts that gave one to its receiver. """
# Imports
import re
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

import msgspec

from clairechan.hub.store.conversations import Conversation, Conversations
from clairechan.hub_protocol.session_messages import SENDERS, received

# Constants
HELD: str = (
	"SELECT e.id, e.conversation, e.kind, e.data, e.at FROM events e JOIN conversations c ON c.id = e.conversation WHERE "
	"(e.kind = 'prompt' AND (e.data LIKE '%<cross-session-message%' OR json_extract(e.data, '$.origin') = 'child')) "
	f"OR (e.kind = 'tool' AND json_extract(e.data, '$.tool') IN ({', '.join('?' * len(SENDERS))})) "
	"OR (e.kind = 'result' AND json_extract(e.data, '$.failed')) ORDER BY e.id"
)
""" The events that may hold a message, or why one did not leave. """
START_CHARS: int = 200
""" How much of its text tells that a message sent is one received, as an older history holds only the start of what was sent. """
PREFIX: str = "ClaireChan - "
""" What `claude_code.terminal.session_name` puts before a conversation's title in the name of its session. """
REFERENCE: re.Pattern[str] = re.compile(r" \[[^\]]*\]$")
""" What tells apart two sessions of the same name in the address of a message. """
ADDRESSES: tuple[str, ...] = ("uds:", "bridge:")
""" How the address of a session starts when a message is not sent to its name. """


# Classes
class Input(msgspec.Struct, frozen=True):
	""" What a session gave the tool that sends a message. """
	to: str = ""
	recipient: str = ""
	""" The same as `to`, in older histories. """
	message: str | dict[str, object] = ""
	""" Its text, or an order to a teammate, which is not a message to read. """


class Held(msgspec.Struct, frozen=True):
	""" What the events of `HELD` hold: a prompt its `text`, a tool call its `input`, its result the `text` of an error. """
	text: str = ""
	input: Input = Input()
	use: str = ""


@dataclass(frozen=True)
class Half:
	""" A message as the history of one of its two sessions holds it. """
	event: int
	at: float
	conversation: str
	other: str
	""" The name or the address of the session at the other end, empty when the history does not tell. """
	text: str
	address: str = ""
	""" Where its sender is answered, for a message received. """
	use: str = ""
	""" The call that sent it. """

	@property
	def start(self) -> str:
		return self.text[:START_CHARS]


class SessionMessage(msgspec.Struct, frozen=True):
	event: int
	""" The number of the event that holds it, in the history of its sender, else of its receiver. """
	at: float
	sender: str
	""" The id of the conversation that sent it, empty for a session the hub does not have. """
	sender_name: str
	receiver: str
	""" The same for the one it was sent to. """
	receiver_name: str
	""" Empty when nothing tells it: the assistant a sister session wrote to, or a session known only by its address. """
	text: str
	refused: str = ""
	""" Why it did not leave, empty when it did. """


class Names:
	""" Which conversation the name or the address of a session stands for: the one that has it as its title,
	else the one whose history holds the other half of a message, as a session may be renamed on its own. """

	def __init__(self, conversations: Sequence[Conversation], sent: Sequence[Half], arrived: Sequence[Half]) -> None:
		self.titles = {each.id: each.title for each in conversations}
		self.named = {each.address: each.other for each in arrived if each.address}
		""" The names the sessions gave with their address. """
		self.known: dict[str, str] = {}
		""" The conversations, by the `key_of` a name or an address. """

		sendings, arrivals = Counter(each.start for each in sent), Counter(each.start for each in arrived)
		by_start = {each.start: each for each in sent}
		for arrival in arrived:
			if sendings[arrival.start] == arrivals[arrival.start] == 1:
				sending = by_start[arrival.start]
				self.known[key_of(sending.other)] = arrival.conversation
				self.known |= dict.fromkeys((key_of(arrival.other), key_of(arrival.address)), sending.conversation)
		self.known |= {key_of(each.title): each.id for each in reversed(conversations)}
		self.known.pop("", None)

	def session(self, other: str) -> tuple[str, str]:
		""" The id and the title of the conversation, or no id and what is known of the session's name. """
		name = self.named.get(other, other)
		if found := self.known.get(key_of(other)) or self.known.get(key_of(name)):
			return found, self.titles[found]
		return "", "" if name.startswith(ADDRESSES) else REFERENCE.sub("", name).removeprefix(PREFIX)


class SessionMessages(Conversations):
	def session_messages(self, conversation: str = "", after: int = 0) -> list[SessionMessage]:
		""" The messages held by the events that follow the one numbered `after`, each once, oldest first:
		those a conversation sent and received, or those of all. """
		sent, arrived, refusals = self.halves()
		names = Names(self.conversations(), sent, arrived)
		waiting: defaultdict[str, list[Half]] = defaultdict(list)
		for half in arrived:
			waiting[half.start].append(half)

		# A text sent to several sessions is first matched where its receiver is known
		found: list[SessionMessage] = []
		for half in sorted(sent, key=lambda each: not names.session(each.other)[0]):
			receiver, name = names.session(half.other)
			text, refused = half.text, refusals.get(half.use, "")
			for arrival in [] if refused else waiting[half.start]:
				if names.session(arrival.other)[0] in ("", half.conversation) and receiver in ("", arrival.conversation):
					waiting[half.start].remove(arrival)
					receiver, name, text = arrival.conversation, names.titles[arrival.conversation], arrival.text
					break
			title = names.titles[half.conversation]
			found.append(SessionMessage(half.event, half.at, half.conversation, title, receiver, name, text, refused))

		for half in [half for left in waiting.values() for half in left]:
			title = names.titles[half.conversation]
			found.append(SessionMessage(half.event, half.at, *names.session(half.other), half.conversation, title, half.text))
		return sorted(
			(each for each in found if each.event > after and conversation in ("", each.sender, each.receiver)),
			key=lambda each: each.event,
		)

	def halves(self) -> tuple[list[Half], list[Half], dict[str, str]]:
		""" The messages as their senders' histories hold them, then as their receivers' do, and why calls failed, by their `use`. """
		sent: list[Half] = []
		arrived: list[Half] = []
		refusals: dict[str, str] = {}
		for row in self.db.execute(HELD, SENDERS):
			held = msgspec.json.decode(row["data"], type=Held)
			if row["kind"] == "prompt":
				arrived += [
					Half(row["id"], row["at"], row["conversation"], each.name, each.text, address=each.address)
					for each in received(held.text)
				]
			elif row["kind"] == "result":
				refusals[held.use] = held.text
			elif isinstance(message := held.input.message, str):
				to = held.input.to or held.input.recipient
				sent.append(Half(row["id"], row["at"], row["conversation"], to, message.strip(), use=held.use))
		return sent, arrived, refusals


# Functions
def key_of(name: str) -> str:
	""" What a conversation's title and the name of its session have in common.

	>>> key_of("ClaireChan - Météo 100 demain [c4e078]") == key_of("Météo & 100% (demain)")
	True
	"""
	return "".join(re.findall(r"[^\W_]+", REFERENCE.sub("", name).removeprefix(PREFIX).casefold()))

