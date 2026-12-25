""" What the core tells her face: what the session does, what her ears heard and what her voice says. """
# Imports
from typing import dataclass_transform

import msgspec
from stouputils.typing import JsonDict

from clairechan.claude_code.hooks import Event
from clairechan.hub_protocol.to_runner import Listed
from clairechan.link import Reply


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class ToFace(msgspec.Struct, frozen=True, tag_field="kind"):
	""" A message of the core to her face. """


class Ear(ToFace):
	""" A message of her ears, with the language of what was just said to her, which her own lines follow. """
	language: str


class Welcome(ToFace, tag="welcome"):
	""" The core took her tools and says where her sister sessions find them, and how her session runs. """
	tools_url: str
	terminal: bool
	""" Whether her session is the terminal of the remote control mode. """
	hub_servers: dict[str, dict[str, str]]
	""" The hub's MCP servers the sister sessions take too, none without a hub. """


class TellChild(ToFace, tag="tell_child"):
	""" The hub has a message for a sister session. """
	id: str
	text: str


class PressChild(ToFace, tag="press_child"):
	""" The hub has a key pressed in the terminal of a sister session at work: `terminal.ESCAPE` stops its turn,
	and `terminal.BACKGROUND` has the commands its turn waits for go on in the background. """
	id: str
	key: str


class AnswerChild(ToFace, tag="answer_child"):
	""" The user answered a `request` of a sister session on the hub, with the `answers` to its questions by their text. """
	id: str
	request: str
	allowed: bool
	answers: dict[str, str] | None = None


class ReleaseChild(ToFace, tag="release_child"):
	""" The hub makes a sister session a conversation: its process ends, which a `released` child then tells. """
	id: str


class RestartChild(ToFace, tag="restart_child"):
	""" The hub picked what a sister session runs with next: its model, its effort, the window it compacts at.
	An empty one, or 0, stays as it is. With an `account`, it goes on with that Claude account instead. """
	id: str
	model: str
	effort: str
	window: int
	account: str = ""


class MakeChild(ToFace, tag="make_child"):
	""" The hub makes one of the PC's conversations a sister session, started on its session, which the core holds no more.
	With a `text`, a sister session whose job is gone starts again on its session and is typed it. """
	conversation: Listed
	text: str = ""


class Hook(ToFace, tag="hook"):
	""" A hook event of the conversation her voice talks to. """
	event: Event


class Permission(ToFace, tag="permission"):
	""" A session asks the user's permission, `request` being the number the verdict will carry. """
	request: int
	tool: str
	input: dict[str, object]
	""" The tool's input, in Claude Code's format. """
	title: str
	""" The conversation asking, empty when her voice talks to it. """
	open: bool = False
	""" Whether her face asked it before it started again: it shows it open, without asking it aloud again. """


class Settled(ToFace, tag="settled"):
	""" A permission request was answered on another device. """
	request: int


class PermissionExpired(ToFace, tag="permission_expired"):
	""" A permission request stops being asked: its session ended or refused it, or left it to Claude Code's dialog when `open`. """
	request: int
	open: bool = False


class Background(ToFace, tag="background"):
	""" A conversation her voice does not talk to ended its turn, with its reply or the error that ended it. """
	title: str
	reply: str
	failed: bool


class Focus(ToFace, tag="focus"):
	""" Her voice talks to another conversation, which runs a turn when `busy`. """
	busy: bool


class ConfirmModel(ToFace, tag="confirm_model"):
	conversation: str
	provider: str
	model: str


class AccountSwitched(ToFace, tag="account_switched"):
	""" The conversation goes on with another Claude account, whose limits had room. """
	account: str


class Cue(Ear):
	""" A message of her ears that holds no words. """


class Woke(Cue, tag="woke"):
	""" Her ears heard the wake phrase. """


class Held(Cue, tag="held"):
	""" The push-to-talk key is held. """


class Released(Cue, tag="released"):
	""" The push-to-talk key was released. """


class Unheard(Cue, tag="unheard"):
	""" Her ears heard nothing to make of what was said. """


class Typing(Cue, tag="typing"):
	""" Her ears take the dictation, which is typed where the focus is. """


class Cancelled(Cue, tag="cancelled"):
	""" Her ears heard the user cancel. """


class Dictated(Ear, tag="dictated"):
	""" Her ears heard a piece of dictation. """
	value: str


class Heard(Ear, tag="heard"):
	""" Her ears heard a request. """
	value: str
	misheard: str
	""" What Whisper wrote of it when Haiku corrected it, empty otherwise. """


class Answered(Ear, tag="answered"):
	""" Her ears heard a yes or a no to the permission request she asks. """
	value: bool


class Replied(Ear, tag="replied"):
	""" Her ears heard the answer to a question of the session. """
	value: str


class EarsBroken(Ear, tag="ears_broken"):
	""" Her ears skipped what they could not load. """
	value: list[str]


class ModuleProblems(ToFace, tag="module_problems"):
	""" The core skipped a module that is broken, such as a voice engine that does not exist. """
	value: list[str]


class Speaking(ToFace, tag="speaking"):
	""" Her voice speaks, the `vowels` giving the time of each one, for her mouth. """
	vowels: tuple[tuple[float, str], ...]


class Tool(ToFace, tag="tool"):
	""" A session calls one of her actions as a tool, whose result is the reply. """
	name: str
	arguments: JsonDict
	""" The arguments, as MCP gives them. """
	ask: int = 0


class Reason(ToFace, tag="reason"):
	""" Her tool is about to act: the reply says why the session must ask the user first. """
	tool: str
	input: JsonDict
	ask: int = 0


class SetAside(ToFace, tag="set_aside"):
	""" A change to her code that broke the app was put aside, for the reason given. """
	reason: str


class Stopped(ToFace, tag="stopped"):
	""" The turn of the conversation her voice talks to was stopped. """


class SessionLost(ToFace, tag="session_lost"):
	""" Claude Code stopped by itself and starts again. """


class SessionStuck(ToFace, tag="session_stuck"):
	""" What holds the hidden screen of her session. """
	screen: str


class ClaudeCodeBroke(ToFace, tag="claude_code_broke"):
	""" The probes found surfaces of Claude Code's `version` whose format is not the one the app reads. """
	version: str
	broken: dict[str, str]


class HubOutdated(ToFace, tag="hub_outdated"):
	""" The hub and the PC speak other versions of the protocol, so that they cannot reach each other until one is updated. """


class RestartWanted(ToFace, tag="restart_wanted"):
	""" A change needs her session started again, which waits for it to run nothing. """


class Servers(ToFace, tag="servers"):
	""" The MCP servers of the user, with their tools as far as they are known, and the rules that deny those switched off. """
	servers: dict[str, list[str]]
	denied: list[str]


class Quitting(ToFace, tag="quitting"):
	""" The app quits, after compacting the conversation for `compacting_s` seconds at most. """
	compacting_s: int


# Constants
Message = (
	Welcome | TellChild | Hook | Permission | Settled | PermissionExpired | Background | Focus | AccountSwitched | Woke | Held
	| Released | Unheard | Typing | Cancelled | Dictated | Heard | Answered | Replied | EarsBroken | ModuleProblems | Speaking | Tool
	| Reason | SetAside | Stopped | SessionLost | SessionStuck | ClaudeCodeBroke | HubOutdated | RestartWanted | Servers | Quitting
	| ConfirmModel | RestartChild | PressChild | AnswerChild | ReleaseChild | MakeChild
)
""" Every message her face reads. """
DECODER: msgspec.json.Decoder[Message | Reply] = msgspec.json.Decoder(Message | Reply)
""" Decodes a line of the core, which may be the reply to a question her face asked. """

