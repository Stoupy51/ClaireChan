""" What her voice asks of the conversations: list them, start one, switch to one or rename the current one. """
# Imports
from typing import TYPE_CHECKING

from clairechan.conversations.registry import Conversation, full_listing, name, pick
from clairechan.i18n import tr

if TYPE_CHECKING:
	from clairechan.app.core import Core


# Functions
def answer(core: Core, op: str, value: str) -> str:
	""" Lists, starts, picks or renames a conversation, and returns what she says about it. """
	match op:
		case "new":
			conversation = core.registry.add(value)
			core.refocus()
			return tr(f"New conversation: {name(conversation)}.", f"Nouvelle conversation : {name(conversation)}.")
		case "switch":
			return switch(core, value)
		case "rename":
			core.registry.current().title = value.strip(" .!?")
			core.registry.save()
			if core.hub:
				core.hub.adopt(core.registry.current())
			return tr(f"Renamed: {value}.", f"Renommée : {value}.")
		case "sister_account":
			return core.pool.for_sister(core.registry.current().account).name
		case _:
			return listing(core)


def switch(core: Core, spoken_name: str) -> str:
	if not (conversation := find(core, spoken_name)):
		return tr(
			f"I don't find the conversation {spoken_name}. Here they are:\n{listing(core)}",
			f"Je ne trouve pas la conversation {spoken_name}. Les voici :\n{listing(core)}",
		)
	core.registry.focus(conversation)
	core.refocus()
	return tr(f"Back to {name(conversation)}.", f"On reprend {name(conversation)}.")


def find(core: Core, spoken_name: str) -> Conversation | None:
	""" The conversation a spoken name means, hers or one of the hub's, which becomes hers. """
	if spoken_name.startswith("session:"):
		session = spoken_name.removeprefix("session:").strip()
		if not session:
			return None
		if local := next((c for c in core.registry.conversations if c.session == session and not c.parent), None):
			return local
		if core.hub:
			return next((core.hub.take(entry) for entry in core.hub.others() if entry.session == session), None)
		return None
	if (conversation := core.registry.find(spoken_name)) or not core.hub:
		return conversation
	others = core.hub.others()
	index = pick(spoken_name, [entry.title for entry in others], offset=len(core.registry.conversations))
	return None if index is None else core.hub.take(others[index])


def listing(core: Core) -> str:
	""" Her conversations, and those of the hub when the PC is its runner. """
	return full_listing(core.registry, [entry.title for entry in core.hub.others()] if core.hub else [])

