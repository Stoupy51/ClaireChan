""" The messages Claude Code's sessions send one another: the block a prompt gives one in, and what `SendMessage` answers. """
# Imports
import re
from collections.abc import Mapping
from dataclasses import dataclass
from html import unescape

import msgspec

# Constants
SEND: str = "SendMessage"
REPLAY: str = "--replay-user-messages"
""" The option of a headless session that has it write the prompts it takes, those of other sessions among them. """
BLOCK: re.Pattern[str] = re.compile(r"<cross-session-message\b([^>]*)>(.*?)(?:</cross-session-message>|\Z)", re.DOTALL)
""" A message in a prompt, its attributes and its text. Claude Code writes its own advice around it when it starts a turn. """
NAME: re.Pattern[str] = re.compile(r'\bfrom-name="([^"]*)"')
ADDRESS: re.Pattern[str] = re.compile(r'\bfrom="([^"]*)"')


# Classes
@dataclass(frozen=True)
class Received:
	name: str
	""" The session that wrote it, empty when Claude Code does not tell. """
	address: str
	""" What an answer to it is sent to, in place of the name. """
	text: str


@dataclass(frozen=True)
class Written:
	""" A headless session took a prompt of another session, whose `text` is its block. """
	text: str


class Sent(msgspec.Struct, frozen=True):
	""" What `SendMessage` returns. """
	success: bool
	message: str


# Functions
def received(prompt: str) -> list[Received]:
	""" The messages of other sessions a prompt holds, as Claude Code may join several.

	>>> received('<cross-session-message from="uds:1" from-name="Tests &amp; CI">\\nFini.\\n</cross-session-message>')
	[Received(name='Tests & CI', address='uds:1', text='Fini.')]
	"""
	def valued(attribute: re.Pattern[str], attributes: str) -> str:
		return unescape(found[1]) if (found := attribute.search(attributes)) else ""

	return [Received(valued(NAME, block[1]), valued(ADDRESS, block[1]), block[2].strip()) for block in BLOCK.finditer(prompt)]


def written_by_peer(origin: Mapping[str, object] | None, prompt: str) -> str:
	""" The block of a prompt whose `origin` is another session, without the advice around it, empty for any other prompt.

	>>> block = '<cross-session-message from-name="Tests">Fini.</cross-session-message>'
	>>> written_by_peer({"kind": "peer"}, f"Another Claude session sent a message:\\n{block}\\n\\nThis came from...") == block
	True
	>>> written_by_peer({"kind": "human"}, block)
	''
	"""
	found = BLOCK.search(prompt) if origin and origin.get("kind") == "peer" else None
	return found[0] if found else ""


def refusal(output: object) -> str:
	""" Why a message did not leave, from what `SendMessage` returned, as an object or its JSON text. Empty for anything else.

	>>> refusal('{"success":false,"message":"No agent is reachable."}'), refusal({"success": True, "message": "Sent"}), refusal("ok")
	('No agent is reachable.', '', '')
	"""
	try:
		sent = msgspec.json.decode(output, type=Sent) if isinstance(output, str) else msgspec.convert(output, Sent)
	# Half an emoji, which a cut output ends with, cannot be read as JSON either
	except (msgspec.DecodeError, UnicodeEncodeError):
		return ""
	return "" if sent.success else sent.message

