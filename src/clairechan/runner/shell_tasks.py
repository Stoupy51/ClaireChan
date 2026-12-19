""" What a runner tells the hub of the work of its conversations: their background commands, and how far their turns are. """
# Imports
import asyncio
import math
from pathlib import Path
from typing import TYPE_CHECKING

from clairechan.claude_code import transcripts
from clairechan.hub_protocol import shell_tasks, to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.runner.client import Runner


# Functions
def transcript_of(runner: Runner, conversation: str) -> tuple[Path, str] | None:
	""" The transcript of a conversation's session on this machine, with the folder it works in, None for one of Codex. """
	process = runner.processes.get(conversation)
	entry = runner.known.get(conversation, to_runner.Listed(id=conversation))
	session = (process.session if process else "") or entry.session
	if not session or (process and process.account.engine != "claude"):
		return None
	cwd = str(process.cwd) if process else entry.cwd
	claude = [account for account in runner.pool.accounts if account.engine == "claude"]
	found = [path for account in claude for path in transcripts.sessions(session, account.projects)]
	return (found[0], cwd) if found else None


def running_since(runner: Runner, conversation: str) -> float:
	""" Since when the Claude Code of a conversation runs, as `Work.read` takes it. """
	return process.started_at if (process := runner.processes.get(conversation)) else math.inf


async def answer(runner: Runner, asked: to_runner.Tasks) -> None:
	found, since = transcript_of(runner, asked.conversation), running_since(runner, asked.conversation)
	await runner.send(await asyncio.to_thread(shell_tasks.answer, asked, found[0] if found else None, since))


async def tell_live(runner: Runner, conversation: str) -> None:
	""" Tells how far a turn is, called at each of its steps. """
	if await runner.pulse.due(conversation) and (found := transcript_of(runner, conversation)):
		told = await asyncio.to_thread(shell_tasks.live, found[0], running_since(runner, conversation))
		await runner.send(to_hub.Event(conversation=conversation, event=told))

