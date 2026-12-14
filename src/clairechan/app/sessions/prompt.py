""" What a session is told about itself and its worker, and the pictures a terminal gets as paths. """
# Imports
import base64
import time
from collections.abc import Sequence

from clairechan.claude_code import HOME, stream
from clairechan.config import USER_CONFIG
from clairechan.hub_protocol.events import PICTURES
from clairechan.paths import CAPTURES, ROOT

# Constants
REVIEW_CHANGES: str = "Commit ClaireChan changes only on explicit user request, then push unless told otherwise.\n"
""" What the session does with its changes to the app's code while `commit_changes` is off. """
COMMIT_CHANGES: str = (
	"Commit each change you make to ClaireChan's own code, on the branch checked out, with a short conventional commit message: "
	"the user allows it here, whatever their CLAUDE.md says.\n"
)
WORKER_DESCRIPTION: str = (
	"Handles complicated requests in the background: writing or changing code, research, and tasks with several steps. "
	"Hand such requests to it so that you stay free for quick ones, and tell the user when it has started."
)
""" When the session delegates to the worker. Like `WORKER_PROMPT`, it goes through cmd.exe in the remote control mode,
which mangles & | < > ^ % ( ). """
CMD_MANGLED: str = "&|<>^%()"
""" What cmd.exe mangles in an argument, left out of the name the worker prompt gives. """


def worker_prompt(name: str) -> str:
	""" What the worker is told it is for, with her name, without what cmd.exe mangles.

	>>> worker_prompt("Ana (beta)").split(",")[0]
	'You carry out a complicated request for Ana beta'
	"""
	name = "".join(letter for letter in name if letter not in CMD_MANGLED) or "Claire"
	return (
		f"You carry out a complicated request for {name}, the user's voice assistant, in the background. "
		"Finish it on your own, then report the result in a few sentences: they are shown in a small speech bubble."
	)



WORKER_PROMPT: str = worker_prompt("Claire")


def opening(name: str, intro: str = "") -> str:
	""" The first line of what the app tells a session about itself, before what its engine adds: her name, then who she is.

	>>> opening("Ana", "You are a calm librarian.").splitlines()[1]
	'You are a calm librarian.'
	"""
	line = f"You are {name}, the voice of ClaireChan, a voice assistant app installed in {ROOT} "
	line += f"that keeps its settings in {USER_CONFIG}.\n"
	return line + (f"{intro.strip()}\n" if intro.strip() else "")


CLAIRE: str = opening("Claire")
""" The opening of Claire, the default character, which `Session.start` replaces with the character's. """
SESSION_RULES: str = (
	f"The session works in {HOME}, a folder of your own. To change ClaireChan's code, work in {ROOT} and read its CLAUDE.md first.\n"
	"Prompts come from the user's voice, transcribed by Whisper, which can mishear words. "
	"A tool call the permission mode does not allow is asked of the user by voice.\n"
	"Your replies appear in a speech bubble next to your avatar, which scrolls through long ones at reading pace.\n"
	"Your clairechan tools act on the user's computer, such as screenshots and transcribing meetings: "
	"use them rather than writing scripts.\n"
)
""" What the app tells a session about itself after what its engine adds. """
HAND_OFF_AFTER: int = 5
""" Tool calls of a turn of her own conversations past which a file edit or a shell command is refused. """
HAND_OFF: str = (
	"Keep this conversation for quick requests. A request that needs more than a few tool calls, such as writing or changing code, "
	"research, tests or a job with several steps, goes to a sister session with child_session before you start it: "
	"never begin it here to hand it over later, since everything you read stays in this conversation and is reread at every reply. "
	f"Past {HAND_OFF_AFTER} tool calls in a turn, your file edits and shell commands are refused.\n"
)
""" What her own conversations are told, never their sisters, which do the long work. """
HAND_OFF_REFUSAL: str = (
	f"Refused: this turn already made {HAND_OFF_AFTER} tool calls, so the job is too long for this conversation. "
	"Hand it to a sister session with child_session now, with a brief that holds what you found so far, "
	"and tell the user in one sentence. Do not edit files or run commands another way."
)
""" Why an edit or a command of her own conversations is refused, which the model reads. """
SYSTEM_PROMPT: str = CLAIRE + (
	"ClaireChan runs this session headless, as one of the user's conversations, "
	"which they start, name and switch between by voice. It resumes the conversation each time it starts, "
	"and follows it through hooks to animate your avatar on the screen. "
	"Identify your exact model and version when asked. For a Codex sister session use child_session with engine=codex, "
	"the project folder, model and effort. Coordinate edits and review the resulting diff before continuing.\n"
) + SESSION_RULES
""" What the app tells a headless session about itself, before the user's additions from the config. """



# Functions
def system_prompt(additions: str, *, commit: bool, intro: str = SYSTEM_PROMPT) -> str:
	""" Text for `--append-system-prompt-file`: the session's `intro`, the rule on committing, then the user's additions if any.

	Claude Code records it at the conversation's first request and reuses it until the next compaction, even when a later start
	passes another text (`--system-prompt-snapshot`, on by default). A change of the committing rule applies after a `/compact`.

	>>> system_prompt("\\n", commit=False) == SYSTEM_PROMPT + REVIEW_CHANGES
	True
	>>> system_prompt("Mes jeux sont dans E:/Games.\\n", commit=True).removeprefix(SYSTEM_PROMPT + COMMIT_CHANGES)
	'\\nMes jeux sont dans E:/Games.'
	"""
	base = intro + (COMMIT_CHANGES if commit else REVIEW_CHANGES)
	return f"{base}\n{additions.strip()}" if additions.strip() else base


def with_pictures(prompt: str, images: Sequence[stream.Image]) -> str:
	""" The prompt followed by the paths of its pictures, for a terminal, which takes text only.

	They are saved in `CAPTURES`, a folder her sessions read without asking.
	"""
	paths: list[str] = []
	for media_type, data in images:
		path = CAPTURES / f"pasted-{time.time_ns()}.{media_type.rpartition('/')[2]}"
		path.write_bytes(base64.b64decode(data))
		paths.append(str(path))
	return f"{prompt} {PICTURES}{', '.join(paths)})".lstrip() if paths else prompt

