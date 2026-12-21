""" What the PC tells the hub of the work of its conversations: their background commands, and how far their turns are. """
# Imports
import asyncio
import math
import time
from pathlib import Path
from typing import TYPE_CHECKING

from clairechan.app import loop
from clairechan.claude_code import transcripts
from clairechan.hub_protocol import shell_tasks, to_runner

if TYPE_CHECKING:
	from clairechan.app.hub_link.bridge import HubBridge


# Functions
def transcript_of(bridge: HubBridge, conversation_id: str) -> tuple[Path, str] | None:
	""" The transcript of a conversation the PC holds, one of hers, a child session's or a terminal's, and the folder it works in. """
	conversation = bridge.core.registry.get(conversation_id)
	child = bridge.child_sessions.get(conversation_id)
	session = (conversation.session if conversation else "") or (child.session if child else "") or conversation_id
	live = bridge.core.sessions.get(conversation_id)
	found = (transcripts.sessions(session, live.account.projects) if live else []) or bridge.core.pool.transcripts(session)
	cwd = (conversation.cwd if conversation else "") or (child.cwd if child else "")
	cwd = cwd or (entry.cwd if (entry := bridge.known.get(conversation_id)) else "")
	return (found[0], cwd) if found else None


def running_since(bridge: HubBridge, conversation_id: str) -> float:
	""" Since when the Claude Code of a conversation runs, as `Work.read` takes it.
	A terminal's is not known to run, nor is that of a child session whose turn ended. """
	if live := bridge.core.sessions.get(conversation_id):
		return time.time() - (time.monotonic() - live.started_at)
	child = bridge.child_sessions.get(conversation_id)
	return 0.0 if child and child.state == "running" else math.inf


def answer(bridge: HubBridge, asked: to_runner.Tasks) -> None:
	found, since = transcript_of(bridge, asked.conversation), running_since(bridge, asked.conversation)

	async def tell() -> None:
		bridge.link.send(await asyncio.to_thread(shell_tasks.answer, asked, found[0] if found else None, since))

	loop.submit(tell())


def tell_live(bridge: HubBridge, conversation_id: str, transcript: Path) -> None:
	since = running_since(bridge, conversation_id)

	async def tell() -> None:
		if await bridge.link.pulse.due(conversation_id):
			bridge.link.tell(conversation_id, await asyncio.to_thread(shell_tasks.live, transcript, since))

	loop.submit(tell())

