""" What the hub tells the client of a call, one frozen `Struct` per message, tagged with its `kind`. """
# Imports
from typing import dataclass_transform

import msgspec


# Classes
@dataclass_transform(frozen_default=True)
class ToCaller(msgspec.Struct, frozen=True, tag_field="kind"):
	""" A message of the hub to the client that calls. """


class Ready(ToCaller, tag="ready"):
	""" The hub listens. """


class Heard(ToCaller, tag="heard"):
	""" What the user said since she last spoke. """
	text: str


class Said(ToCaller, tag="said"):
	""" A line she says, whose sound follows: 16-bit mono samples, `rate` of them a second. """
	text: str
	rate: int


class Duck(ToCaller, tag="duck"):
	""" Whether her voice goes lower, while what is heard over it is checked for words. """
	on: bool


class Hush(ToCaller, tag="hush"):
	""" The user cut her off: what is left of her lines is dropped. """


class Failed(ToCaller, tag="failed"):
	""" The model did not answer, for this reason. """
	text: str

