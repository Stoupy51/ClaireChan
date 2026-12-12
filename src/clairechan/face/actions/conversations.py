""" The user's conversations: listed, started, switched to and renamed, which the core keeps. """
# Imports
from clairechan.face.actions.base import Action, Group, Parameter, ask_core
from clairechan.link import to_core

# Constants
GROUP: Group = Group("conversations", "Conversations", vital=True)
ACTIONS: list[Action] = [
	Action(
		name="conversations",
		description="Lists the user's conversations, numbered newest first, the one their voice talks to marked.",
		phrases=r"(?:(?:liste|montre(?:-moi)?|affiche|donne-moi|list|show(?: me)?) )?(?:les |mes |the |my )?conversations",
		run=lambda _: conversation("list"),
		threaded=True,
	),
	Action(
		name="new_conversation",
		description="Starts a new conversation, which the user's voice talks to from then on: this one ends here for them. "
		"Only when the user asks for a new conversation or another subject apart, in any words.",
		phrases=r"(?:(?:ouvre|démarre|commence|lance|start|open) )?(?:une |a )?(?:nouvelle conversation|new conversation)"
		r"(?: (?:sur|à propos de|pour|about|on|for|nommée|called) (?P<title>.+))?",
		run=lambda arguments: conversation("new", arguments.get("title") or ""),
		parameters={"title": Parameter("What it is about, in a few words.")},
		threaded=True,
	),
	Action(
		name="switch_conversation",
		description="Has the user's voice talk to another of their conversations, on the PC or on the hub, picked by its number "
		"in the conversations tool or by words of its title: their next requests go there, and this one ends here for them. "
		"Only when the user asks to go back to or move to another conversation or subject, in any words. "
		"Call the conversations tool first when the title is not clear.",
		phrases=r"(?:reprends?|retourne (?:sur|à|dans)|reviens (?:sur|à|dans)|passe (?:sur|à|dans)|bascule (?:sur|dans)"
		r"|switch to|go back to|resume) (?:la |the )?conversation (?P<name>.+)",
		run=lambda arguments: conversation("switch", arguments["name"] or ""),
		parameters={"name": Parameter("Conversation number, title words or session:<exact thread ID>.", required=True)},
		threaded=True,
	),
	Action(
		name="rename_conversation",
		description="Renames the conversation the user's voice talks to. Only when the user asks.",
		phrases=r"(?:renomme|rename) (?:la |cette |the |this )?conversation (?:en |to |as )?(?P<title>.+)",
		run=lambda arguments: conversation("rename", arguments["title"] or ""),
		parameters={"title": Parameter("Its new title.", required=True)},
		threaded=True,
	),
]


# Functions
def conversation(op: str, value: str = "") -> str:
	""" Has the core list, start, pick or rename a conversation, and returns what it says about it. """
	return ask_core(to_core.Converse(op=op, value=value))

