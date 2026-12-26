""" What a session that takes a conversation over is told of it: moved from another machine or engine, or cut during a turn. """

def told_again(prompts: list[str]) -> str:
	""" What a session is told of a turn that was cut, with the user's `prompts` it had not answered, as it goes on with it.

	>>> print(told_again(["Range le Bureau."]))
	The last turn was cut before it ended: the app or Claude Code started again, or the account reached its limits.
	A restart that was asked for is done. "No response requested." is written by Claude Code: it answers nothing.
	Go on with that turn, the user waits for an answer to:
	<message>
	Range le Bureau.
	</message>
	"""
	said = "".join(f"\n<message>\n{prompt}\n</message>" for prompt in prompts)
	return (
		"The last turn was cut before it ended: the app or Claude Code started again, or the account reached its limits.\n"
		'A restart that was asked for is done. "No response requested." is written by Claude Code: it answers nothing.\n'
		f"Go on with that turn{f', the user waits for an answer to:{said}' if said else '.'}"
	)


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


def call_notice(lines: list[tuple[str, str]]) -> str:
	""" What a session is told before the user's message of the voice call they had since the last one, empty when they had none.

	>>> print(call_notice([("User", "On garde le bleu."), ("Claire", "D'accord.")]), end="")
	<voice_call>
	Since the last message, the user talked with a voice model that speaks for you:
	User: On garde le bleu.
	Claire: D'accord.
	</voice_call>
	<BLANKLINE>
	>>> call_notice([])
	''
	"""
	if not lines:
		return ""
	said = "\n".join(f"{role}: {text}" for role, text in lines)
	return f"<voice_call>\nSince the last message, the user talked with a voice model that speaks for you:\n{said}\n</voice_call>\n\n"


def handoff(turns: list[tuple[str, str]]) -> str:
	""" The text put before the new request: the prompts and replies, by `User` or `Claire`, empty when there are none.

	>>> print(handoff([("User", "Range le Bureau."), ("Claire", "C'est rangé.")]), end="")
	Conversation history, oldest first:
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
	said = "\n".join(f"{role}: {text}" for role, text in turns)
	return (
		f"Conversation history, oldest first:\n<history>\n{said}\n</history>\n"
		"Go on from there. The request that follows is the user's new one.\n\n"
	)

