""" The turns a plan's limit ended, taken up again once it resets, in the conversations the user asked it of. """
# Imports
import asyncio
import time
from typing import TYPE_CHECKING

from clairechan.hub import placement, to_client
from clairechan.hub.store import Conversation
from clairechan.hub_protocol import to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
MARGIN_S: int = 60
""" How long after a limit's reset its conversation is told to go on, the reset being told to the minute. """
POLL_S: float = 10.0


# Functions
async def ask(hub: Hub, conversation: Conversation, at: int) -> None:
	""" Keeps when the conversation goes on by itself: `MARGIN_S` after the reset `at`, never with 0. """
	conversation.resume_at = at + MARGIN_S if at else 0
	hub.store.save(conversation)
	await hub.broadcast(to_client.changed(conversation))


async def follow(hub: Hub) -> None:
	""" Sends each conversation that is due the prompt to go on, as long as the hub runs: any prompt ends its wait. """
	while True:
		for conversation in hub.store.conversations():
			if 0 < conversation.resume_at <= time.time():
				await placement.prompt(hub, conversation.id, to_runner.CONTINUE, [])
		await asyncio.sleep(POLL_S)

