""" The messages the sessions send one another, as a conversation's history holds them: the tools that send one,
and the prompts that give one to its receiver. """
# Imports
import re

from clairechan.claude_code import peers
from clairechan.i18n import tr

# Constants
SENDERS: tuple[str, ...] = (peers.SEND, "mcp__clairechan__tell_assistant", "clairechan.tell_assistant")
""" The tools that send one, `tell_assistant` being named by Claude Code, then by Codex. Its text is their `message`. """
SISTER: re.Pattern[str] = re.compile(
	r"(?:The sister session|La session sœur) (.+?) "
	r"(?:writes to you, it is not the user:|t'écrit, ce n'est pas l'utilisateur :) (.*)",
	re.DOTALL,
)
""" The prompt `sister_prompt` writes. """


# Functions
def sister_prompt(name: str, message: str) -> str:
	""" What `tell_assistant` has the assistant read, which tells it that the user does not speak. """
	return tr(
		f"The sister session {name} writes to you, it is not the user: {message}",
		f"La session sœur {name} t'écrit, ce n'est pas l'utilisateur : {message}",
	)


def received(prompt: str) -> list[peers.Received]:
	""" The messages of other sessions a prompt holds, none for one of the user.

	>>> received(sister_prompt("Tests", "Fini."))
	[Received(name='Tests', address='', text='Fini.')]
	>>> received("Lance les tests.")
	[]
	"""
	if found := SISTER.fullmatch(prompt):
		return [peers.Received(found[1], "", found[2])]
	return peers.received(prompt)

