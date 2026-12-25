""" What the hub tells a runner, `clairechan-runner` or the PC app's core as one: the conversations to run and what became of them.
One frozen `Struct` per message, tagged with its `kind`: each end decodes a frame once, in `connection.py`, and matches its class. """
# Imports
from typing import Literal, dataclass_transform

import msgspec

# Constants
CLEAR: str = "/clear"
""" The prompt that points a conversation at the session it names, new to clear its context or the one a clear left to undo it:
its agent stops, and its next prompt goes to that session. """
CONTINUE: str = 'Continue. Answer my last message if it has no answer: "No response requested." is written by Claude Code.'
""" What a conversation is told to take up a turn its account's limits ended. """
type McpServer = Literal["maps", "clairechan", "ask_first"]
""" What a session's request is for: the hub's mind maps, the PC's actions, or the hook asking the PC if one needs the user's word. """


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class ToRunner(msgspec.Struct, frozen=True, tag_field="kind"):
	""" A message of the hub to a runner. """


@dataclass_transform(frozen_default=True)
class Listed(msgspec.Struct, frozen=True):
	""" A conversation as the hub lists it, the same record its clients are told. """
	id: str
	title: str = ""
	runner: str = ""
	""" The machine whose Claude Code holds it, empty before its first prompt. """
	account: str = ""
	updated: float = 0.0
	cwd: str = ""
	""" The folder its sessions work in, empty for her own folder. """
	session: str = ""
	child: str = ""
	""" One of `running`, `done` or `failed` for a sister session started in the background, empty for a conversation. """
	model: str = ""
	effort: str = ""
	reviewer: str = ""
	""" Both as the user picked them, empty for the default of the machine that runs it. """
	autocompact: int = 0
	""" The tokens its context fills before it is compacted, 0 for the default of the machine that runs it. """
	resume_at: int = 0
	""" Unix seconds when the hub tells it to go on after its plan's limits, 0 unless the user asked for that. """
	account_picked: bool = False
	""" Whether the user picked its account by hand, which it then leaves only once that account refuses a turn. """


class Picture(msgspec.Struct, frozen=True, omit_defaults=True):
	""" A picture pasted into a prompt. """
	type: str
	""" Its media type. """
	data: str
	""" Its bytes in base64. """
	path: str = ""
	""" The file a reply linked it from. """


class Dropped(msgspec.Struct, frozen=True):
	""" An item dropped into the hub's page, as a browser describes it: never with its path. """
	name: str
	size: int = 0
	modified: float = 0.0
	""" When it was last modified, in milliseconds since 1970. """
	folder: bool = False


class About(ToRunner):
	""" A message about one conversation. """
	conversation: str


class Piece(About):
	""" A piece of the files of a conversation's session, which the machine that receives it adds to its copy. """
	session: str
	cwd: str
	file: str
	""" Its path from the session's project folder. """
	offset: int
	size: int
	""" The size of the whole file as the sender read it. """
	data: str
	""" What follows `offset`, in base64. """
	restart: bool | msgspec.UnsetType = msgspec.UNSET
	""" Set when the file shrank: the copy of it starts over. """


class Prompt(About, tag="prompt", kw_only=True):
	""" A prompt for a conversation, with the history a session that cannot resume it is told first. """
	session: str = ""
	""" The session its machine resumes it from, empty when it has none. """
	account: str = ""
	account_picked: bool = False
	cwd: str = ""
	title: str = ""
	text: str
	history: str = ""
	images: list[Picture] = []
	moved: bool = False
	""" Whether the conversation came from another machine without its copy. """
	model: str = ""
	effort: str = ""
	reviewer: str = ""
	autocompact: int = 0
	notice: str | msgspec.UnsetType = msgspec.UNSET
	""" What a session that resumes a conversation copied from another machine is told before the prompt. """


class ChildPrompt(About, tag="child_prompt"):
	""" A message to type into a sister session, which only the PC runs. """
	text: str
	images: list[Picture]


class Promote(About, tag="promote"):
	""" The user makes a sister session at rest a conversation of its machine (`adopt` tells it), or the reverse (`child`, `made`). """


class Verdict(About, tag="verdict"):
	""" The answer of a device to the permission request `request`, with the `answers` picked for a question. """
	request: str
	allowed: bool
	answers: dict[str, str] | None = None


class Stop(About, tag="stop"):
	""" The user stopped the conversation's turn. """


class Background(About, tag="background"):
	""" The user has the commands the conversation's turn waits for go on in the background, which lets the turn go on. """


class Context(About, tag="context"):
	""" The conversation's session is asked what fills its context. """


class Tasks(About, tag="tasks"):
	""" A client asks for the background commands of the conversation, with the output of `task` when it names one. """
	request: str
	task: str = ""


class Model(About, tag="model"):
	""" The user picked what the next turn runs with, `account` empty when left as it is, `release` once they hold it no more. """
	model: str = ""
	effort: str = ""
	reviewer: str = ""
	autocompact: int = 0
	account: str = ""
	release: bool = False


class Rename(About, tag="rename"):
	title: str


class Focus(About, tag="focus"):
	""" Her voice talks to this conversation, to none when it is empty: the PC only. """


class Forget(About, tag="forget"):
	""" The conversation was deleted or moved to another machine: its session here stops. """


class Unqueue(About, tag="unqueue"):
	""" The user cancelled a prompt the runner holds until its session takes it, which that runner numbered `key`. """
	key: int


class MatrixSet(ToRunner, tag="matrix_set"):
	""" A client flips a switch of the tool matrix, which the PC owns. """
	path: str
	on: bool
	revision: int = 0


class SignIn(ToRunner, tag="sign_in"):
	""" The hub asks this machine to start a fresh provider login, or forwards its single-use code. """
	request: str
	engine: str
	name: str
	code: str = ""


class Prefer(ToRunner, tag="prefer"):
	""" The account the user picked for new conversations, which leave it as it nears its limits. Empty for the runner's first. """
	account: str


class Limits(ToRunner, tag="limits"):
	""" A client asks for the plan limits now, which the PC reads again and tells. """


class Locate(ToRunner, tag="locate"):
	""" A client asks where the items dropped into its page lie, which only the PC can tell. """
	request: str
	items: list[Dropped]


class Reveal(ToRunner, tag="reveal"):
	""" A client asks the PC to show one of its files in File Explorer, which `located` answers. """
	path: str


class Video(ToRunner, tag="video"):
	""" A client asks for `length` bytes, 0 for all, from `start` of the video at `path`, in `cwd` or else at one of `near`. """
	request: str
	path: str
	cwd: str
	near: list[str] = []
	start: int = 0
	length: int = 0


class Transcribe(ToRunner, tag="transcribe"):
	""" A finished dictation, 16-bit mono at 16 kHz in base64, for the PC's Whisper to write. """
	request: str
	sound: str


class McpCall(ToRunner, tag="mcp_call"):
	""" A session of another machine, `runner`, calls the PC: the `mcp` request of that runner, which `mcp_answer` answers. """
	runner: str
	call: str
	server: McpServer
	request: msgspec.Raw


class McpAnswer(ToRunner, tag="mcp_answer"):
	""" The answer to the `mcp` request of the same `call`, also what the PC sends the hub for an `mcp_call`. """
	call: str
	answer: msgspec.Raw
	""" The JSON-RPC response, `null` for a notification, or the reply to the hook of `ask_first`, `null` to say nothing. """
	runner: str | msgspec.UnsetType = msgspec.UNSET
	""" The machine the PC's answer goes to. """


class Conversations(ToRunner, tag="conversations"):
	""" Every conversation of the hub, told when a runner connects and when conversations were imported. """
	conversations: list[Listed]


class Conversation(Listed, ToRunner, tag="conversation"):
	""" A conversation was created or changed. """


class Deleted(About, tag="deleted"):
	""" A client deleted the conversation. """


class Held(ToRunner, tag="copies", omit_defaults=True):
	""" The sizes of the files the keeper holds of each conversation's copy, which the sender goes on from. """
	held: dict[str, dict[str, int]]
	steps: dict[str, list[str]] = {}
	""" The digests of the steps the hub keeps of the runner's recent sister sessions, which their telling goes on from. """


class Copied(About, tag="copied"):
	""" A piece did not follow what the keeper holds of that file: `size` is what it holds. """
	file: str
	size: int


class Copy(Piece, tag="copy"):
	""" A piece of the copy of a conversation another machine holds, which the PC keeps; also what a runner sends the hub. """


class Uncopy(About, tag="uncopy"):
	""" The copy of the conversation is deleted: its rules keep it on its machine. """


class CopyWanted(About, tag="copy_wanted"):
	""" The hub wants the copy of the conversation brought up to date. """


class Carry(Piece, tag="carry"):
	""" A piece of the copy that goes with a conversation to the machine it moves to. """


class Carried(About, tag="carried"):
	""" Every piece of a conversation's copy was sent: the machine it moved to resumes `session` from them. """
	session: str = ""
	cwd: str = ""
	account: str = ""


# Constants
Message = (
	Prompt | ChildPrompt | Verdict | Stop | Context | Model | Rename | Focus | Forget | Unqueue | MatrixSet | Prefer | Locate | Reveal
	| SignIn | Limits | McpAnswer | Conversations | Conversation | Deleted | Held | Copied | Copy | Uncopy | CopyWanted
	| Carry | Carried | Tasks | McpCall | Video | Transcribe | Background | Promote
)
""" Every message a runner reads. """
DECODER: msgspec.json.Decoder[Message] = msgspec.json.Decoder(Message)
ENCODER: msgspec.json.Encoder = msgspec.json.Encoder()
""" Writes a message of the hub, which goes out as a text frame. """

