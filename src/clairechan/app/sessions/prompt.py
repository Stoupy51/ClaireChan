""" What a session is told about itself, and the pictures a terminal gets as paths. """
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
	"Run commands with the Bash tool, which is Git Bash: paths and quoting there cause fewer errors than in PowerShell. "
	"Use the PowerShell tool only when no Bash command can do the job.\n"
)
""" What the app tells a session about itself after what its engine adds. """
HAND_OFF: str = (
	"Do the work yourself, here. An agent is always a sister session, never the Agent tool. "
	"Start none unless the user asks or says yes. Only for a large job, such as a big refactor or long research, "
	"ask them before you start it whether it goes to a sister session with child_session or is done here.\n"
)
""" Told to the conversation attached to the PC's voice only. """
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

