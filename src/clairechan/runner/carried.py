""" The copy of a conversation that moved to a runner's machine, put where its next session resumes it. """
# Imports
import asyncio
from typing import TYPE_CHECKING

from clairechan.claude_code import transcripts
from clairechan.conversations.registry import folder_of
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.copier import Sent

if TYPE_CHECKING:
	from clairechan.runner.client import Runner


# Functions
async def take(runner: Runner, message: to_runner.Carried) -> None:
	""" Puts the copy among the transcripts of the conversation's account, or of the first Claude one. """
	conversation, session = message.conversation, message.session
	folder = await asyncio.to_thread(runner.carried.files, conversation)
	if folder is None or not session:
		return
	await runner.forget(conversation)
	claude = [account for account in runner.pool.accounts if account.engine == "claude"]
	if not claude:
		return
	named = runner.pool.find(message.account or claude[0].name)
	account = named if named.engine == "claude" else claude[0]
	await asyncio.to_thread(transcripts.place, session, folder, account.projects, folder_of(message.cwd))
	runner.copier.sent[conversation] = Sent(sizes=await asyncio.to_thread(runner.carried.sizes, conversation))
	await asyncio.to_thread(runner.carried.delete, conversation)

