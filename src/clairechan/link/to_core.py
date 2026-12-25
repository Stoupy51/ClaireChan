""" What her face tells the core: what the user asked of her, which tools she offers and what her sister sessions did. """
# Imports
from typing import dataclass_transform

import msgspec
from stouputils.typing import JsonDict

from clairechan.hub_protocol.to_hub import Asked
from clairechan.link import Reply


# Classes
# Pyright reads `frozen` of a class where it is written, not of its subclasses, which msgspec makes frozen too
@dataclass_transform(frozen_default=True)
class ToCore(msgspec.Struct, frozen=True, tag_field="kind"):
	""" A message of her face to the core. """


class OfferedGroup(msgspec.Struct, frozen=True, kw_only=True):
	""" A group of her actions, as `matrix.Group` holds it, with the names of its actions. """
	id: str
	title: str
	theme: str
	servers: list[str]
	vital: bool
	tools: list[str]


class Offer(ToCore):
	""" What the actions she loaded give: the tools of each role, the phrases her ears match and the tool matrix. """
	tools: dict[str, list[JsonDict]]
	""" The tools of the `main` and `child` roles, in the format MCP lists them. """
	phrases: dict[str, str]
	""" The regex of each action's phrases, by its name. """
	matrix: JsonDict
	""" The tool matrix as `matrix.Matrix.as_json` gives it. """
	groups: list[OfferedGroup]


class Hello(Offer, tag="hello"):
	""" Her face started, and offers what it has. """


class Tools(Offer, tag="tools"):
	""" The tool matrix changed, and her face offers what it now leaves on. """


class Type(ToCore, tag="type"):
	""" A prompt for the conversation her voice talks to, written by the user or, with an `origin`, by the app. """
	text: str
	origin: str


class ConfirmModel(ToCore, tag="confirm_model"):
	conversation: str
	model: str


class RestartSession(ToCore, tag="restart_session"):
	""" Start her session again. """


class Interrupt(ToCore, tag="interrupt"):
	""" Stop the turn of her session. """


class OpenSession(ToCore, tag="open_session"):
	""" Open the Remote Control session in the browser. """


class Compact(ToCore, tag="compact"):
	""" Nothing happened for a while and no turn runs: compact the conversation of her session. """


class Converse(ToCore, tag="conversation"):
	""" Lists, starts, picks (`switch`) or renames a conversation, as `op` says: the reply says what she says about it. """
	op: str
	value: str = ""
	ask: int = 0


class Say(ToCore, tag="say"):
	""" Her voice says a text in a style. """
	text: str
	style: int


class Hush(ToCore, tag="hush"):
	""" Her voice stops speaking. """


class Volume(ToCore, tag="volume"):
	""" The volume of her voice, picked in the tray. """
	value: float


class Asking(ToCore, tag="asking"):
	""" Her ears listen for the answer to a permission request, or to the `questions` of the session, while `on`. """
	on: bool
	questions: bool = False


class Cancel(ToCore, tag="cancel"):
	""" Her ears drop what they were listening to. """


class Verdict(ToCore, tag="verdict"):
	""" The answer to the permission request `request`: None when nobody gave one, with the `answers` picked for a question. """
	request: int
	allowed: bool | None
	answers: dict[str, str] | None = None


class Meeting(ToCore, tag="meeting"):
	""" Starts transcribing the meeting, or stops it when not `on`: the reply says what she says about it. """
	on: bool
	ask: int = 0


class Child(ToCore, tag="child"):
	""" What a sister session did since the last time, which the hub shows among the conversations. """
	id: str
	name: str
	state: str
	""" `running`, `done` or `failed`, `made` for one of the PC's conversations that became one, or `released` once its process
	ended for the PC to resume its session itself. """
	session: str = ""
	cwd: str = ""
	start: int = 0
	""" How many events came before `events`. """
	events: list[JsonDict] = []
	""" The steps its transcript gained, in the format the hub shows. """
	asked: list[Asked] | None = None
	""" The requests it waits on now, None when they are not known. """


class ChildRefused(ToCore, tag="child_refused"):
	""" A sister session did not take what the hub asked of it, for the reason in `text`. """
	conversation: str
	text: str


class AgentsLogged(ToCore, tag="agents_logged"):
	""" The usage log of her agents gained a line. """


class Free(ToCore, tag="free"):
	""" Nothing runs any more and she has left: the moment to apply a change to the app's code. """


class Quit(ToCore, tag="quit"):
	""" Quit the app. """


class RestartApp(ToCore, tag="restart_app"):
	""" Start the app again. """


# Constants
Message = (
	Hello | Tools | Type | ConfirmModel | RestartSession | Interrupt | OpenSession | Compact | Converse | Say | Hush | Volume | Asking
	| Cancel | Verdict | Meeting | Child | ChildRefused | AgentsLogged | Free | Quit | RestartApp
)
""" Every message the core reads. """
DECODER: msgspec.json.Decoder[Message | Reply] = msgspec.json.Decoder(Message | Reply)
""" Decodes a line of her face, which may be the reply to a question the core asked. """

