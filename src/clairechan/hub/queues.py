""" The prompts waiting for a turn or a runner, which the clients see and may cancel. """
# Imports
import asyncio
from dataclasses import dataclass
from typing import TYPE_CHECKING

from clairechan.hub import placement, to_client
from clairechan.hub.store import Conversation
from clairechan.hub_protocol import to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Classes
@dataclass(frozen=True)
class Waiting:
	""" A prompt the hub keeps until its conversation's turn ends or its runner comes back, with the pictures it carries. """
	id: int
	text: str
	images: list[to_runner.Picture]


@dataclass(frozen=True)
class Held:
	""" A prompt a runner gave its session during a turn, which the runner numbered `key`. """
	id: int
	text: str
	key: int


# Functions
async def wait_for_runner(hub: Hub, conversation: Conversation, text: str, images: list[to_runner.Picture]) -> None:
	""" Queues a prompt for the runner that holds the conversation while it is away, the clients told it is late after `grace`. """
	await enqueue(hub, conversation.id, text, images)
	if conversation.id not in hub.waits and conversation.id not in hub.late:
		hub.waits[conversation.id] = asyncio.create_task(release_later(hub, conversation.id))


async def release_later(hub: Hub, conversation_id: str) -> None:
	""" Once `grace` passed, tells the clients the runner is late, its queue still waiting for it. """
	await asyncio.sleep(hub.grace)
	hub.waits.pop(conversation_id, None)
	conversation = hub.store.conversation(conversation_id)
	if conversation and conversation.runner not in hub.runners:
		hub.late.add(conversation_id)
		await tell_queue(hub, conversation_id)
		hub.copying.late(conversation_id)
	elif conversation_id not in hub.busy:
		await release(hub, conversation_id)


async def resume_queues(hub: Hub, runner: str) -> None:
	""" Sends a runner that came back the queues of the conversations it holds, which waited for it. """
	for conversation_id in list(hub.queues):
		conversation = hub.store.conversation(conversation_id)
		if conversation and conversation.runner == runner and conversation_id not in hub.busy:
			if wait := hub.waits.pop(conversation_id, None):
				wait.cancel()
			await release(hub, conversation_id)


async def release(hub: Hub, conversation_id: str) -> None:
	""" Sends the prompts that waited for the conversation's turn, in the order they were sent. """
	waiting = hub.queues.pop(conversation_id, [])
	if not waiting:
		return
	await tell_queue(hub, conversation_id)
	for item in waiting:
		await placement.prompt(hub, conversation_id, item.text, item.images)


async def hold(hub: Hub, conversation_id: str, text: str, key: int) -> None:
	""" Shows a prompt a runner holds during a turn, such as one said to the PC, until its session takes it.
	Cancelled here, the runner is told to drop it by its `key`. """
	hub.queued += 1
	hub.held.setdefault(conversation_id, []).append(Held(id=hub.queued, text=text, key=key))
	await tell_queue(hub, conversation_id)


async def took(hub: Hub, conversation_id: str, kind: str) -> None:
	""" Drops the held prompts the session took: all of them once its turn ended, else the first one. """
	held = hub.held.get(conversation_id)
	if not held or kind not in ("prompt", "reply", "failed", "died"):
		return
	if kind == "prompt":
		held.pop(0)
	else:
		held.clear()
	await tell_queue(hub, conversation_id)


async def unqueue(hub: Hub, conversation_id: str, number: int) -> None:
	""" Drops a waiting prompt: from the hub's queue, or from the runner that holds it. """
	hub.queues[conversation_id] = [item for item in hub.queues.get(conversation_id, []) if item.id != number]
	held = hub.held.get(conversation_id, [])
	for item in [item for item in held if item.id == number]:
		held.remove(item)
		if conversation := hub.store.conversation(conversation_id):
			await hub.tell_runner(conversation, to_runner.Unqueue(conversation=conversation_id, key=item.key))
	await tell_queue(hub, conversation_id)


async def send_now(hub: Hub, conversation: Conversation) -> None:
	""" Interrupts the running turn, whose end sends what waits for it.
	Stopping drops what the runner holds for the turn, which the hub takes into its own queue first. """
	if conversation.id not in hub.busy:
		return
	held = [Waiting(id=item.id, text=item.text, images=[]) for item in hub.held.pop(conversation.id, [])]
	hub.queues[conversation.id] = held + hub.queues.get(conversation.id, [])
	await tell_queue(hub, conversation.id)
	await hub.tell_runner(conversation, to_runner.Stop(conversation=conversation.id))
	hub.stopping.add(conversation.id)
	hub.after_turn.add(conversation.id)


async def enqueue(hub: Hub, conversation_id: str, text: str, images: list[to_runner.Picture]) -> None:
	""" Puts a prompt at the end of the conversation's queue, which the clients see. """
	hub.queued += 1
	hub.queues.setdefault(conversation_id, []).append(Waiting(id=hub.queued, text=text, images=images))
	await tell_queue(hub, conversation_id)


async def tell_queue(hub: Hub, conversation_id: str) -> None:
	""" Tells the clients the conversation's queue, and whether its runner is late: an emptied queue waits for it no more. """
	if not hub.queues.get(conversation_id):
		hub.late.discard(conversation_id)
		if wait := hub.waits.pop(conversation_id, None):
			wait.cancel()
	items = queue_of(hub, conversation_id)
	await hub.broadcast(to_client.Queue(conversation=conversation_id, items=items, late=conversation_id in hub.late))


def queue_of(hub: Hub, conversation_id: str) -> list[to_client.Queued]:
	""" What a client is shown of a conversation's queue: each prompt's number, text, and how many pictures it carries. """
	held = [to_client.Queued(id=item.id, text=item.text, images=0, held=True) for item in hub.held.get(conversation_id, [])]
	waiting = hub.queues.get(conversation_id, [])
	return held + [to_client.Queued(id=item.id, text=item.text, images=len(item.images), held=False) for item in waiting]


async def follow_turn(hub: Hub, conversation_id: str, kind: str, runner: str) -> None:
	""" Keeps track of the conversation's running turn, and sends its queue at the turn's next step, or once it ended. """
	if kind == "prompt":
		hub.busy[conversation_id] = runner
	elif kind in ("reply", "failed", "died"):
		hub.busy.pop(conversation_id, None)
		hub.after_turn.discard(conversation_id)
		hub.stopping.discard(conversation_id)
	await took(hub, conversation_id, kind)
	if kind in ("said", "tool", "reply", "failed", "died") and conversation_id not in hub.after_turn:
		await release(hub, conversation_id)


async def forget_turns(hub: Hub, runner: str) -> None:
	""" The turns a runner ran are lost with it, and its background commands. The queues of those turns wait for it to come back,
	and go to whichever runner takes the conversations now if it does not within `grace`. """
	for conversation_id in list(hub.live):
		if (conversation := hub.store.conversation(conversation_id)) and conversation.runner == runner:
			del hub.live[conversation_id]
	for conversation_id in [conversation for conversation, by in hub.busy.items() if by == runner]:
		del hub.busy[conversation_id]
		hub.after_turn.discard(conversation_id)
		await took(hub, conversation_id, "died")
		if hub.queues.get(conversation_id) and conversation_id not in hub.waits:
			hub.waits[conversation_id] = asyncio.create_task(release_later(hub, conversation_id))

