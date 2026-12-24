""" What the hub tells the PWA, over the page's WebSocket: the conversations, what happens in them, and what the PC shows.

One frozen `Struct` per message, tagged with its `kind`. The `conversation` message is the one the runners read (`to_runner`),
with whether the hub rewrote a sister session's steps; `deleted` is the runners' too and `located` the one the PC sent
(`to_hub`), each passed on as it is. The `event` message holds
the step it tells as the history API gives it, a `dict` of its `id`, `kind` and `at` and the fields of its kind.
"""
# Imports
from typing import dataclass_transform

import msgspec

from clairechan.hub.store import Conversation
from clairechan.hub.store.maps import AnyChange, MapEntry
from clairechan.hub.store.works import Work
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.matrix_tree import Theme


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class ToClient(msgspec.Struct, frozen=True, tag_field="kind"):
	""" A message of the hub to a client. """


class Queued(msgspec.Struct, frozen=True):
	""" A prompt waiting for its conversation's turn or its runner, as a client shows it. """
	id: int
	text: str
	images: int
	""" How many pictures it carries. """
	held: bool
	""" Whether a runner holds it for its session, rather than the hub for a turn. """


class Limit(msgspec.Struct, frozen=True, omit_defaults=True):
	""" How much of its windows an account used, and whether its calls still pass, as its runner last told. """
	used: dict[str, float]
	allowed: bool
	account: str
	resets: dict[str, int] = {}

	@classmethod
	def of(cls, event: to_hub.Limits) -> Limit:
		return cls(used=event.used, allowed=event.allowed, account=event.account, resets=event.resets)


class Switches(msgspec.Struct, frozen=True):
	""" The PC's tool matrix as the hub keeps it, with the time the PC told it, in seconds since 1970. """
	revision: int
	off: list[str]
	themes: list[Theme]
	at: float


class Look(msgspec.Struct, frozen=True):
	""" Her name, skin and face as the PC last told them, none of them before it ever did. """
	name: str | msgspec.UnsetType = msgspec.UNSET
	skin: str | msgspec.UnsetType = msgspec.UNSET
	face: str | msgspec.UnsetType = msgspec.UNSET
	""" A PNG as a data URL, empty when what the PC sent was refused. """


class Hello(ToClient, tag="hello"):
	""" Everything a client needs to show the conversations, told when it connects and when conversations were imported.
	`renew` asks the client for a new token, set only when it connects. """
	conversations: list[to_runner.Listed]
	runners: list[str]
	limits: dict[str, Limit]
	""" By account. """
	voice: str
	""" The conversation the PC's voice talks to. """
	busy: list[str]
	protocol: int
	""" The version of the hub's protocol, which a page of another version reloads for. """
	machines: dict[str, str]
	""" The name to show for each machine, by its id. """
	speech: bool
	""" Whether the hub has a voice. """
	queues: dict[str, list[Queued]]
	late: list[str]
	""" The conversations whose runner is away past the hub's grace. """
	matrix: Switches | None
	appearance: Look
	accounts: Accounts
	live: dict[str, to_hub.Live]
	""" How far each conversation's turn is, which its `live` events go on telling. """
	works: dict[str, Work]
	""" The idea of a mind map each conversation works on, which the `work` messages go on telling. """
	renew: bool | msgspec.UnsetType = msgspec.UNSET


class Changed(to_runner.Conversation, kw_only=True):
	""" A conversation created or changed, as the runners read it, and for a sister session whether the hub rewrote
	the steps it keeps of it, which the clients then read again. """
	rewritten: bool | msgspec.UnsetType = msgspec.UNSET


class Usage(ToClient, tag="usage"):
	""" The size of a conversation after a turn, and whether it is large enough for the PWA to suggest a new one. """
	conversation: str
	context: int
	heavy: bool


class Context(ToClient, tag="context"):
	""" What fills the conversation's context, with the tokens it gained since the measure before. """
	conversation: str
	model: str
	used: int
	window: int
	categories: list[to_hub.Category]
	mcp_tools: list[str]
	mcp_deferred: list[str]
	agents: list[str]
	added: int
	estimated: bool | msgspec.UnsetType = msgspec.UNSET

	def grown(self, used: int) -> Context:
		""" The same context once it holds `used` tokens. The same size keeps the gain that led to it.

		>>> first = Context(
		... 	conversation="c1", model="m", used=900, window=1000, categories=[], mcp_tools=[], mcp_deferred=[], agents=[], added=0,
		... )
		>>> first.grown(1500).added, first.grown(1500).grown(1500).added
		(600, 600)
		"""
		return msgspec.structs.replace(self, used=used, added=used - self.used if used != self.used else self.added)


class Voice(ToClient, tag="voice"):
	""" The conversation the PC's voice talks to, none when it is empty. """
	conversation: str


class Queue(ToClient, tag="queue"):
	""" The prompts waiting in a conversation, and whether the runner they wait for is late. """
	conversation: str
	items: list[Queued]
	late: bool


class Runners(ToClient, tag="runners"):
	""" The runners that are connected. """
	runners: list[str]


class Accounts(ToClient, tag="accounts", omit_defaults=True):
	""" The accounts the connected runners' new conversations may go to, and the one the user picked, empty for none. """
	names: list[str]
	preferred: str
	by_runner: dict[str, list[str]] = {}
	labels: dict[str, str] = {}
	models: dict[str, dict[str, list[str]]] = {}
	""" The models each runner of a Codex account offers, by runner. """
	versions: dict[str, dict[str, str]] = {}
	""" The version each alias of Claude's models resolves to, by runner. """


class Machines(ToClient, tag="machines"):
	""" The names the user gave the machines, by id. """
	machines: dict[str, str]


class Matrix(ToClient, tag="matrix"):
	""" The PC's tool matrix, as it last told it. """
	matrix: Switches


class Appearance(ToClient, tag="appearance"):
	""" Her name and face. """
	appearance: Look


class Takeover(ToClient, tag="takeover"):
	""" The machine that holds a conversation stayed away: another one may resume it. """
	conversation: str
	runner: str
	""" The machine that may. """


class Event(ToClient, tag="event"):
	""" What happened in a conversation, as a step of its history. """
	conversation: str
	event: Fields


class Maps(ToClient, tag="maps"):
	""" The mind maps, told when one is created, renamed or deleted. """
	maps: list[MapEntry]


class MapChanged(ToClient, tag="map_changed"):
	""" Changes made to a map, which brought it to `revision`, with the `batch` the page that made them named them by. """
	map: str
	revision: int
	changes: list[AnyChange]
	batch: str = ""


class Working(ToClient, tag="work"):
	""" The idea of a mind map a conversation works on, as its session said it or the user corrected it, none when `map` is empty. """
	conversation: str
	map: str
	idea: str


class Dismissed(ToClient, tag="dismissed"):
	""" The user took a conversation out of the live view. """
	conversation: str


class Error(ToClient, tag="error"):
	""" Something the user asked failed, as a line for the page, about a conversation when it has one. """
	text: str
	conversation: str | msgspec.UnsetType = msgspec.UNSET


# Constants
Message = (
	Hello | Changed | to_runner.Deleted | Usage | Context | Voice | to_hub.Located | Queue | Runners | to_hub.SignInStatus
	| Accounts | Machines | Matrix | Appearance | Takeover | Event | Maps | MapChanged | Working | Dismissed | Error
)
""" Every message of the hub to a client. """
type Fields = dict[str, object]
""" What a step carries besides its `kind`. """
ENCODER: msgspec.json.Encoder = msgspec.json.Encoder()
""" Writes a message to a client, which goes out as a text frame. """


# Functions
def encode(message: Message) -> str:
	""" A message of the hub as the text frame a socket sends.

	>>> encode(Voice(conversation="c1"))
	'{"kind":"voice","conversation":"c1"}'
	>>> encode(Error(text="No runner is connected."))
	'{"kind":"error","text":"No runner is connected."}'
	"""
	return ENCODER.encode(message).decode()


def changed(conversation: Conversation) -> Changed:
	""" The message that tells the clients and the runners a conversation was created or changed.

	>>> changed(Conversation("c1", title="Le site", runner="pc")).runner
	'pc'
	"""
	return Changed(**msgspec.structs.asdict(conversation.public()))


def frame(conversation: str, kind: str, fields: Fields) -> Event:
	""" The `event` message of a `kind` of step, with its `fields`, among which the number and time the hub gave it.

	>>> encode(frame("c1", "reply", {"id": 3, "text": "Fait."}))
	'{"kind":"event","conversation":"c1","event":{"kind":"reply","id":3,"text":"Fait."}}'
	"""
	return Event(conversation=conversation, event={"kind": kind} | fields)


def fields_of(event: to_hub.Events | to_hub.Live) -> tuple[str, Fields]:
	""" The `kind` of an event of a runner, and the fields it carries, as the hub keeps them and passes them on.

	>>> fields_of(to_hub.Reply(text="Fait."))
	('reply', {'text': 'Fait.'})
	"""
	fields: Fields = msgspec.to_builtins(event)
	return str(fields.pop("kind")), fields

