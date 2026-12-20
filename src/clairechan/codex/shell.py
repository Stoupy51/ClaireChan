""" How Codex words the commands it runs. """
# Imports
import shlex


# Functions
def unwrapped(command: str) -> str:
	""" The script of a command Codex runs as `<shell> -c <script>`, which is what its user reads, else the command itself.

	>>> unwrapped(r'''"D:\\Programs\\Git\\bin\\bash.exe" -c 'cd "$j"; sed -n '"'"'1,9p'"'"' a.py' ''')
	'cd "$j"; sed -n \\'1,9p\\' a.py'
	>>> unwrapped("git status")
	'git status'
	"""
	try:
		words = shlex.split(command)
	except ValueError:
		return command
	return words[2] if len(words) == 3 and words[1] in {"-c", "-lc"} else command

