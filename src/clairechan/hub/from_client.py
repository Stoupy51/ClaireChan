""" What the PWA tells the hub, over the page's WebSocket: what the user does to a conversation.

One frozen `Struct` per message, tagged with its `kind`. The hub decodes a frame once, in `clients.serve`,
and `clients.on_message` matches on the class it gets.
"""
# Imports
from typing import dataclass_transform

import msgspec

from clairechan.hub_protocol.to_runner import Dropped, Picture


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class FromClient(msgspec.Struct, frozen=True, tag_field="kind"):
	""" A message of a client to the hub. """


class About(FromClient):
	""" A message about one conversation. """
	conversation: str


class Prompt(FromClient, tag="prompt"):
	""" A prompt for a conversation, a new one when `conversation` is empty, started on the `runner`, model and effort picked. """
	conversation: str = ""
	text: str = ""
	images: list[Picture] = []
	runner: str = ""
	model: str = ""
	effort: str = ""
	reviewer: str = ""
	autocompact: int = 0


class Speak(FromClient, tag="speak"):
	""" The conversation whose replies the client says aloud, none when it is empty. """
	conversation: str = ""


class Unqueue(About, tag="unqueue"):
	""" The user cancelled a prompt waiting in the conversation, by the number the hub gave it. """
	id: int


class Stop(About, tag="stop"):
	""" The user stopped the conversation's turn. """


class Delete(About, tag="delete"):
	""" The user deleted the conversation. """


class Rename(About, tag="rename"):
	title: str


class Verdict(About, tag="verdict"):
	""" The user's answer to the permission request `request`, with the `answers` picked for a question. """
	request: str
	allowed: bool
	answers: dict[str, str] | None = None


class Move(About, tag="move"):
	""" The user handed the conversation to another machine. """
	runner: str = ""


class Voice(FromClient, tag="voice"):
	""" The user has the PC's voice talk to this conversation, to none when it is empty. """
	conversation: str


class Context(About, tag="context"):
	""" The user opened what fills the conversation's context. """


class Unclear(About, tag="unclear"):
	""" The user took back the last clear of the conversation's context. """


class Prefer(FromClient, tag="prefer"):
	""" The user picked the account new conversations go to. """
	account: str


class Limits(FromClient, tag="limits"):
	""" The user asked for the plan limits now. """


class Locate(FromClient, tag="locate"):
	""" Items dropped into the page, whose paths only the PC can tell. """
	request: str
	items: list[Dropped]


class Reveal(FromClient, tag="reveal"):
	""" The user clicked the path of a picture, which the PC shows in File Explorer. """
	path: str


class MatrixSet(FromClient, tag="matrix_set"):
	""" The user flipped a switch of the PC's tool matrix, as `revision` of it showed it. """
	path: str
	on: bool
	revision: int = 0


class SignIn(FromClient, tag="sign_in"):
	runner: str
	engine: str
	name: str
	code: str = ""


class NameMachine(FromClient, tag="name_machine"):
	""" The user named a machine, which an empty name gives its id back. """
	machine: str
	name: str


class Model(About, tag="model"):
	""" The user picked what the conversation's next turn runs with, its `account` empty when they left it as it is. """
	model: str = ""
	effort: str = ""
	reviewer: str = ""
	autocompact: int = 0
	account: str = ""
	release: bool = False
	""" The account they had picked is held no more. """


class Resume(About, tag="resume"):
	""" The user had the conversation go on by itself once its plan's limit resets, at `at` in Unix seconds, or with 0 no more. """
	at: int


class SendNow(About, tag="send_now"):
	""" The user had what waits for the running turn go at once, which interrupts it. """


class Background(About, tag="background"):
	""" The user has the commands the running turn waits for go on in the background, and what waits for the turn go to it. """


class Promote(About, tag="promote"):
	""" The user makes a sister session a conversation like the others, or a conversation a sister session. """


class Work(About, tag="work"):
	""" The user said which idea of a mind map the conversation works on, none when `map` is empty. """
	map: str = ""
	idea: str = ""


class Dismiss(About, tag="dismiss"):
	""" The user took the conversation out of the live view, which shows it again at its next turn. """


# Constants
Known = Stop | SendNow | Background | Delete | Rename | Move | Context | Unclear | Model | Resume | Promote | Work | Dismiss
""" The messages about a conversation the hub must have, and ignores otherwise. """
Message = SignIn | Prompt | Speak | Unqueue | Verdict | Voice | Limits | Locate | Reveal | MatrixSet | Prefer | NameMachine | Known
""" Every message of a client. """
DECODER: msgspec.json.Decoder[Message] = msgspec.json.Decoder(Message)

