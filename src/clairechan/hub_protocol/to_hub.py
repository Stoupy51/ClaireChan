""" What a runner tells the hub, `clairechan-runner` or the PC app's core as one: the conversations it holds and what they do.

One frozen `Struct` per message, tagged with its `kind`. The `event` kind carries a second discriminator, its `type`,
which msgspec cannot read in the same union: an `Event` struct has the tag `type`, and `decode` reads a frame's `kind` first,
then decodes it as a message or as an event. The hub decodes a frame once, and its dispatchers match on the class it gets.
"""
# Imports
from typing import Literal, dataclass_transform

import msgspec

from clairechan.conversations.permission import Detail
from clairechan.hub_protocol.to_runner import Copy, Picture


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class ToHub(msgspec.Struct, frozen=True, tag_field="kind"):
	""" A message of a runner to the hub. """


@dataclass_transform(frozen_default=True)
class Event(msgspec.Struct, frozen=True, tag_field="type", kw_only=True):
	""" What happened in a conversation the runner holds, the `event` kind of the messages: one subclass for each `type`. """
	kind: Literal["event"] = "event"
	conversation: str


class Kinded(msgspec.Struct):
	""" The `kind` and `type` a frame says it is, to choose how it is decoded and to name the one that is dropped. """
	kind: str = ""
	type: str = ""


class Adopt(ToHub, tag="adopt"):
	""" The runner holds a conversation it started by itself, such as one the PC app's voice talks to. """
	conversation: str
	title: str = ""


class Uncopy(ToHub, tag="uncopy"):
	""" The rules of the runner keep the conversation on its machine: the hub deletes the copy it held of it. """
	conversation: str


class Mirror(ToHub, tag="mirror"):
	""" The sizes of the files the PC holds of the copies of the conversations other machines hold, sent when it connects. """
	held: dict[str, dict[str, int]]


class Child(ToHub, tag="child"):
	""" A sister session the PC started in the background, with the steps its transcript gained since its `start` first ones. """
	conversation: str
	title: str = ""
	state: str = ""
	""" One of `running`, `done` or `failed`. """
	session: str = ""
	cwd: str = ""
	start: int = 0
	events: list[dict[str, object]] = []
	""" The steps in the format the hub keeps, each with its own `kind`. """


class Located(ToHub, tag="located"):
	""" The paths of the items a client dropped into its page, which only the PC can tell. """
	request: str
	paths: list[str]


class Item(msgspec.Struct, frozen=True):
	""" A group of actions or a server of the matrix, with its tools. """
	id: str
	title: str
	tools: list[str]


class Theme(msgspec.Struct, frozen=True):
	""" A theme of the matrix, with the groups and servers it holds. """
	id: str
	title: str
	items: list[Item]


class Matrix(ToHub, tag="matrix"):
	""" The PC's tool matrix, which the hub shows and keeps for while the PC is away. """
	revision: int
	off: list[str]
	themes: list[Theme]


class Appearance(ToHub, tag="appearance"):
	""" Her name and the face of her skin, which the phones show, and what the hub's ears hear with. """
	name: str
	skin: str
	face: str
	""" A PNG as a data URL. """
	icon: str | msgspec.UnsetType = msgspec.UNSET
	""" Her face in a disc, an ICO as a data URL, which the PWA's favicon and its installed icon are made of. """
	glossary: dict[str, tuple[str, ...]] | msgspec.UnsetType = msgspec.UNSET
	""" Her terms, each with the ways Whisper misheard it. """
	correct: bool | msgspec.UnsetType = msgspec.UNSET
	""" Whether the messages said to the phone are corrected with the glossary. """


class Agent(msgspec.Struct, frozen=True):
	""" What a background agent used, the last line of the PC's usage log, its time in seconds since 1970. """
	agent: str
	session: str
	description: str
	model: str
	turns: int
	peak_context: int
	input: int
	output: int
	cache_read: int
	cache_write: int
	at: float


class Agents(ToHub, tag="agents"):
	""" What each background agent of the PC used, which the hub's consumption page shows with the turns. """
	agents: list[Agent]


class Focus(ToHub, tag="focus"):
	""" The conversation the PC's voice talks to, none when it is empty. """
	conversation: str


class Prompt(Event, tag="prompt"):
	""" A prompt the runner was given another way than by the hub, such as said to the PC's microphone. """
	text: str
	origin: str | msgspec.UnsetType = msgspec.UNSET
	""" Who wrote it when the app did, such as `child` for a child session's report. """
	heard: str | msgspec.UnsetType = msgspec.UNSET
	""" What Whisper wrote of it when Haiku corrected it. """

	@classmethod
	def of(cls, conversation: str, text: str, origin: str, heard: str) -> Prompt:
		""" The prompt, with who wrote it and what Whisper heard of it only when there is one.

		>>> Prompt.of("c1", "Salut", "", "").origin
		UNSET
		"""
		return cls(conversation=conversation, text=text, origin=origin or msgspec.UNSET, heard=heard or msgspec.UNSET)


class Session(Event, tag="session"):
	""" The session its machine resumes the conversation from, and the account it runs on. """
	session: str
	account: str = ""


class Usage(Event, tag="usage"):
	""" What a turn used, the size of the conversation after it, and the model and account that ran it. """
	input: int = 0
	output: int = 0
	cache_read: int = 0
	cache_write: int = 0
	cost: float = 0.0
	duration_ms: int = 0
	steps: int = 0
	context: int = 0
	model: str = ""
	account: str = ""


class Category(msgspec.Struct, frozen=True):
	""" A part of what fills a context. """
	id: str
	name: str
	tokens: int
	kind: str
	""" One of `used`, `free`, `buffer` (kept for compaction) or `deferred` (tools out of the window). """


class Context(Event, tag="context"):
	""" What fills the conversation's context, in the shape `claude_code.usage.breakdown` gives. """
	model: str
	used: int
	window: int
	categories: list[Category]
	mcp_tools: list[str]
	mcp_deferred: list[str]
	agents: list[str]
	estimated: bool | msgspec.UnsetType = msgspec.UNSET
	""" Set when the hub worked it out from a terminal session's copy, which cannot be asked. """


class Limits(Event, tag="limits"):
	""" How much of its windows the account used, and whether its calls still pass. """
	used: dict[str, float]
	allowed: bool
	account: str


class Waiting(Event, tag="waiting"):
	""" A prompt the runner holds during a turn until its session takes it, which the hub shows and may cancel by its `key`. """
	text: str
	key: int


class Said(Event, tag="said"):
	""" A text written between two tool calls. """
	text: str


class Tool(Event, tag="tool"):
	""" A tool call, its input shortened. """
	tool: str
	input: dict[str, object]
	use: str | msgspec.UnsetType = msgspec.UNSET
	""" The id its result carries, which Codex gives none. """


class Result(Event, tag="result"):
	""" What a tool call returned, next to the call whose `use` it shares. """
	use: str
	failed: bool
	text: str
	images: list[Picture]


class Asked(Event, tag="asked"):
	""" A tool call waiting for the user's permission, which `request` names in the verdict. """
	request: str
	tool: str
	input: dict[str, object] | msgspec.UnsetType = msgspec.UNSET
	detail: Detail | msgspec.UnsetType = msgspec.UNSET


class Place(Event, tag="place"):
	""" Where and how a conversation works, which the hub shows above its thread. """
	cwd: str
	branch: str
	model: str
	effort: str


class Reply(Event, tag="reply"):
	""" The reply that ends a turn. """
	text: str


class Failed(Event, tag="failed"):
	""" The turn failed or was stopped. """
	text: str


class Died(Event, tag="died"):
	""" The conversation's session stopped before its turn ended. """


# Constants
Message = Adopt | Copy | Uncopy | Mirror | Child | Located | Matrix | Appearance | Agents | Focus
""" Every message of a runner but its events. The `copy` is the one the hub passes on to the PC as it is. """
Events = (
	Prompt | Session | Usage | Context | Limits | Waiting | Said | Tool | Result | Asked | Place | Reply | Failed | Died
)
""" Every event of a runner. """
Frame = Message | Events
""" Everything a runner sends. """
MESSAGES: msgspec.json.Decoder[Message] = msgspec.json.Decoder(Message)
EVENTS: msgspec.json.Decoder[Events] = msgspec.json.Decoder(Events)
ENCODER: msgspec.json.Encoder = msgspec.json.Encoder()
""" Writes a frame of a runner, which goes out as a text frame. """


# Functions
def decode(line: str | bytes) -> Frame:
	""" A frame of a runner, read once as the event or the message it says it is.

	Raises:
		msgspec.DecodeError: The frame is no JSON, or no message of a runner.

	>>> decode('{"kind": "focus", "conversation": "c1"}')
	Focus(conversation='c1')
	>>> decode('{"kind": "event", "type": "reply", "conversation": "c1", "text": "Fait."}')
	Reply(text='Fait.', kind='event', conversation='c1')
	"""
	if msgspec.json.decode(line, type=Kinded).kind == "event":
		return EVENTS.decode(line)
	return MESSAGES.decode(line)


def kind_of(line: str | bytes) -> str:
	""" What a frame says it is, its `kind` and its `type` for an event, `?` when it is no JSON object that has a kind.

	>>> kind_of('{"kind": "event", "type": "reply", "text": 3}'), kind_of('{"kind": "say"}'), kind_of('{"text": "hi"}')
	('event/reply', 'say', '?')
	>>> kind_of("hello")
	'?'
	"""
	try:
		said = msgspec.json.decode(line, type=Kinded)
	except msgspec.DecodeError:
		return "?"
	return f"{said.kind}/{said.type}" if said.type else said.kind or "?"

