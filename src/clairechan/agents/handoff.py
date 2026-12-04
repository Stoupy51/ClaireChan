""" What a session that takes a conversation over is told of it, when it cannot resume it: on another machine or engine. """
# Constants
TURNS: int = 20
""" How many of the last prompts and replies it is told. """
CHARS: int = 1500
""" The most of each of them it is told. """


# Functions
def moved_notice(before: str, machine: str, folder: str, servers: list[str]) -> str:
	""" What a session that resumes a conversation copied from another machine is told before the next request:
	its history opens on that machine's folder, system and tools, which did not all follow it.

	>>> notice = moved_notice("pc", "server", "", ["clairechan"])
	>>> notice.startswith("This conversation went on until now on the machine pc and goes on here, on server,")
	True
	>>> "The working folder is now her own folder." in notice, "may be missing here: clairechan." in notice
	(True, True)
	"""
	where = f"now {folder}" if folder else "now her own folder"
	tools = f" The tools of these MCP servers, called there, may be missing here: {', '.join(servers)}." if servers else ""
	return (
		f"This conversation went on until now on the machine {before} and goes on here, on {machine}, from a copy of its session. "
		"What was said and done there stays true of that machine: its folders, files and running tasks did not follow, "
		f"and neither did the permissions granted there. The working folder is {where}.{tools} "
		"Check what you need again before relying on it.\n\n"
	)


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

