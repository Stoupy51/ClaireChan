""" What fills the context of a session no pipe can ask, such as one in a terminal or a child session. """
# Imports
import subprocess
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from clairechan.app.sessions import session
from clairechan.claude_code import AGENT_FLAGS, stream, usage
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import context_of

# Constants
CONTEXT_WAIT_S: float = 60.0
""" How long the copy of a session that tells what fills its context may take, its MCP servers starting first. """


# Functions
def measure_copy(
	session_id: str, folder: Path, env: dict[str, str], tell: Callable[[to_hub.Context], None], options: Sequence[str] = (),
) -> None:
	""" Asks a copy of a session what fills its context, on a thread of its own, and tells each answer. Claude Code answers it
	from the transcript without a model call, keeps the copy nowhere and leaves the session as it was. """
	# Someone waits for the answer: at the lowest priority it comes too late while the conversations' builds keep every core busy
	def read() -> None:
		copy = ["--resume", session_id, "--fork-session", "--no-session-persistence", *options]
		try:
			done = subprocess.run(
				[*session.COMMAND, *stream.OPTIONS, *copy], input=usage.measure(f"context-{time.monotonic_ns()}"), cwd=folder, env=env,
				capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=CONTEXT_WAIT_S, creationflags=AGENT_FLAGS,
				check=False,
			)
		except subprocess.TimeoutExpired:
			return
		answers = [line for line in done.stdout.splitlines() if "control_response" in line]
		for event in [event for line in answers for event in stream.read(line) if isinstance(event, usage.Measured)]:
			tell(context_of(event.breakdown))

	threading.Thread(target=read, daemon=True, name="context").start()

