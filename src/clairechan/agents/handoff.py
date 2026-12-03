""" What a session that takes a conversation over is told of it, when it cannot resume it: on another machine or engine. """
# Constants
TURNS: int = 20
""" How many of the last prompts and replies it is told. """
CHARS: int = 1500
""" The most of each of them it is told. """


# Functions
def handoff(turns: list[tuple[str, str]]) -> str:
	""" The text put before the new request: the last prompts and replies, by `User` or `Claire`, empty when there are none.

	>>> print(handoff([("User", "Range le Bureau."), ("Claire", "C'est rangé.")]), end="")
	This conversation started in another session, which cannot be resumed here. Here is what was said, oldest first:
	<history>
	User: Range le Bureau.
	Claire: C'est rangé.
	</history>
	Go on from there. The request that follows is the user's new one.
	<BLANKLINE>
	>>> handoff([])
	''
	"""
	if not turns:
		return ""
	said = "\n".join(f"{role}: {text[:CHARS]}" for role, text in turns[-TURNS:])
	return (
		"This conversation started in another session, which cannot be resumed here. "
		f"Here is what was said, oldest first:\n<history>\n{said}\n</history>\n"
		"Go on from there. The request that follows is the user's new one.\n\n"
	)

