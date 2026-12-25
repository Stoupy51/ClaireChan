""" What a runner tells the hub, `clairechan-runner` or the PC app's core as one: the conversations it holds and what they do.

One frozen `Struct` per message, tagged with its `kind`. The `event` message carries what happened in one conversation
as a `Struct` of its own, tagged with its `kind` too. The hub decodes a frame once, and its dispatchers match on the class it gets.
"""
# Imports
from typing import dataclass_transform

import msgspec

from clairechan.conversations.permission import Detail
from clairechan.conversations.usage_log import Agent
from clairechan.hub_protocol.matrix_tree import Theme
from clairechan.hub_protocol.shell_tasks import Live, Tasks
from clairechan.hub_protocol.to_runner import Copy, McpAnswer, McpServer, Picture


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class ToHub(msgspec.Struct, frozen=True, tag_field="kind"):
	""" A message of a runner to the hub. """


@dataclass_transform(frozen_default=True)
class Happened(msgspec.Struct, frozen=True, tag_field="kind"):
	""" What happened in a conversation the runner holds: one subclass for each `kind` of event. """


class Adopt(ToHub, tag="adopt"):
	""" The runner holds a conversation it started by itself, such as one the PC app's voice talks to. """
	conversation: str
	title: str = ""


class Transcribed(ToHub, tag="transcribed"):
	""" What the PC wrote of the `transcribe` of the same `request`. """
	request: str
	text: str


class Uncopy(ToHub, tag="uncopy"):
	""" The rules of the runner keep the conversation on its machine: the hub deletes the copy it held of it. """
	conversation: str


class Mirror(ToHub, tag="mirror"):
	""" The sizes of the files the PC holds of the copies of the conversations other machines hold, sent when it connects. """
	held: dict[str, dict[str, int]]


class Child(ToHub, tag="child"):
	""" A sister session: the steps its transcript gained since its `start` first ones, and what it `asked`, None when unknown. """
	conversation: str
	title: str = ""
	state: str = ""
	""" One of `running`, `done` or `failed`, empty to tell only what the session runs with. """
	model: str = ""
	""" The alias of its model, empty when unknown, its `effort` then saying nothing. """
	effort: str = ""
	session: str = ""
	cwd: str = ""
	start: int = 0
	events: list[dict[str, object]] = []
	asked: list[Asked] | None = None


class Located(ToHub, tag="located"):
	""" The paths of the items a client dropped into its page, or of the file it asked to see, which only the PC can tell. """
	request: str
	paths: list[str]


class VideoPiece(ToHub, tag="video_piece"):
	""" A piece of the video of the same `request`, `size` bytes in all, in base64, `more` until the last one. Empty, no video. """
	request: str
	data: str
	more: bool
	size: int = 0
	path: str = ""


class Mcp(ToHub, tag="mcp"):
	""" A session of the runner sends a JSON-RPC request, or a hook's payload to `ask_first`, which `mcp_answer` answers. """
	call: str
	request: msgspec.Raw
	server: McpServer = "maps"


class Matrix(ToHub, tag="matrix"):
	""" The PC's tool matrix, which the hub shows and keeps for while the PC is away, and the tools other machines may call. """
	revision: int
	off: list[str]
	themes: list[Theme]
	remote: list[dict[str, object]] = []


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


class Agents(ToHub, tag="agents"):
	""" What each background agent of the PC used, which the hub's consumption page shows with the turns. """
	agents: list[Agent]


class SignInStatus(ToHub, tag="sign_in_status"):
	""" Transient instructions returned to the device which requested sign-in. """
	request: str
	status: str
	url: str = ""
	code: str = ""


class Accounts(ToHub, tag="accounts", omit_defaults=True):
	""" The accounts the runner's new conversations may go to, told as it connects. """
	names: list[str]
	labels: dict[str, str] = {}
	models: dict[str, list[str]] = {}
	""" The models its Codex account offers, which the hub offers in place of Claude's, none when it runs Claude. """
	versions: dict[str, str] = {}
	""" The version each alias of Claude's models resolves to on that machine, such as 5.6 for `opus`. """


class Focus(ToHub, tag="focus"):
	""" The conversation the PC's voice talks to, none when it is empty. """
	conversation: str


class Event(ToHub, tag="event"):
	conversation: str
	event: Events | Live


class Prompt(Happened, tag="prompt"):
	""" A prompt the runner was given another way than by the hub, such as said to the PC's microphone. """
	text: str
	origin: str | msgspec.UnsetType = msgspec.UNSET
	""" Who wrote it when the app did, `child` for a child session's report, `app` for a turn that was cut and is taken up again. """
	heard: str | msgspec.UnsetType = msgspec.UNSET
	""" What Whisper wrote of it when Haiku corrected it. """

	@classmethod
	def of(cls, text: str, origin: str, heard: str) -> Prompt:
		""" The prompt, with who wrote it and what Whisper heard of it only when there is one. """
		return cls(text=text, origin=origin or msgspec.UNSET, heard=heard or msgspec.UNSET)


class Session(Happened, tag="session"):
	""" The session its machine resumes the conversation from, and the account it runs on. """
	session: str
	account: str = ""


class Usage(Happened, tag="usage"):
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


class Context(Happened, tag="context"):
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


class Limits(Happened, tag="limits", omit_defaults=True):
	""" How much of its windows the account used, and whether its calls still pass. """
	used: dict[str, float]
	allowed: bool
	account: str
	resets: dict[str, int] = {}
	""" Unix seconds by window. """


class Waiting(Happened, tag="waiting"):
	""" A prompt the runner holds during a turn until its session takes it, which the hub shows and may cancel by its `key`. """
	text: str
	key: int


class Said(Happened, tag="said"):
	""" A text written between two tool calls. """
	text: str


class Thought(Happened, tag="thought"):
	""" A summary of the model's reasoning, which the hub shows folded, told only by a machine that has it shown. """
	text: str


class Tool(Happened, tag="tool", omit_defaults=True):
	""" A tool call, its input shortened. """
	tool: str
	input: dict[str, object]
	use: str | msgspec.UnsetType = msgspec.UNSET
	""" The id its result carries, which Codex gives none. """
	added: int = 0
	removed: int = 0
	""" The lines it adds to and removes from a file it writes, as its diff counts them. """


class Result(Happened, tag="result"):
	""" What a tool call returned, next to the call whose `use` it shares. """
	use: str
	failed: bool
	text: str
	images: list[Picture]


class Asked(Happened, tag="asked"):
	""" A tool call waiting for the user's permission, which `request` names in the verdict. """
	request: str
	tool: str
	input: dict[str, object] | msgspec.UnsetType = msgspec.UNSET
	detail: Detail | msgspec.UnsetType = msgspec.UNSET


class Answered(Happened, tag="answered"):
	""" The user answered a permission request, by voice or on any device: the others close its card. """
	request: str


class Expired(Happened, tag="expired"):
	""" A permission request waited as long as the settings allow: the card of the `asked` event with its `request` shows closed. """
	request: str


class Place(Happened, tag="place"):
	""" Where and how a conversation works, which the hub shows above its thread. """
	cwd: str
	branch: str
	model: str
	effort: str


class Reply(Happened, tag="reply", omit_defaults=True):
	text: str
	images: dict[str, Picture] = {}
	""" Pictures by their original Markdown destination, before the hub gives them a name. """


class Failed(Happened, tag="failed", omit_defaults=True):
	""" The turn failed or was stopped. """
	text: str
	retry_at: int = 0
	""" Unix seconds when the plan's limit that ended it resets, 0 when it failed for another reason. """


class Died(Happened, tag="died"):
	""" The conversation's session stopped before its turn ended. """


# Constants
Message = SignInStatus | Adopt | Copy | Uncopy | Mirror | Child | Located | Mcp | Matrix | Appearance | Agents | Accounts | Focus
""" Every message of a runner but its events and the rest of `Frame`. The `copy` is the one the hub passes on to the PC as it is. """
Events = (
	Prompt | Session | Usage | Context | Limits | Waiting | Said | Tool | Result | Asked | Answered | Expired | Place
	| Thought | Reply | Failed | Died
)
""" Every event an agent tells, which its runner passes on. """
Frame = Message | McpAnswer | Tasks | VideoPiece | Transcribed | Event
""" Everything a runner sends, the `mcp_answer` being the PC's to a call of another machine. """
DECODER: msgspec.json.Decoder[Frame] = msgspec.json.Decoder(Frame)
ENCODER: msgspec.json.Encoder = msgspec.json.Encoder()

