""" The sister sessions a runner started in the background, which the clients see among the conversations. """
# Imports
import time
from typing import TYPE_CHECKING

import msgspec
from stouputils.typing import JsonDict

from clairechan.hub import live_view, placement, runners, to_client
from clairechan.hub.store import CHILD_STATES, Conversation, Store
from clairechan.hub_protocol import steps, to_hub, to_runner
from clairechan.hub_protocol.events import PICTURES

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
LIVE_STEPS: int = 20
""" The most steps of a child session sent to the clients one by one: past that, they read its history again. """
RECENT_S: float = 86400.0
""" The age of the sister sessions a runner is told the kept steps of as it connects: it tells an older one from the start. """


# Functions
async def only_followed(hub: Hub, conversation: Conversation) -> bool:
	""" Says whether a sister session runs on a machine that only tells what it does, and then tells the clients so:
	the PC alone can type into one, restart it or resume it. """
	if not conversation.child or conversation.runner == "pc":
		return False
	await hub.broadcast(to_client.Error(conversation=conversation.id, text="This sister session is only followed from here."))
	return True


async def prompt_child(hub: Hub, conversation: Conversation, text: str, images: list[to_runner.Picture]) -> None:
	""" Has the runner type the message into a sister session.
	Nothing is kept here: it comes back with the child's steps, once typed, and takes its pictures then. """
	if await only_followed(hub, conversation):
		return
	pictures = placement.fit(images)
	typed = to_runner.ChildPrompt(conversation=conversation.id, text=text, images=pictures)
	if not await hub.send_runner(conversation.runner, typed):
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="No runner is connected."))
	elif pictures:
		hub.sent_pictures.setdefault(conversation.id, []).append((f"{text} {PICTURES}".lstrip(), pictures))


async def promote(hub: Hub, conversation: Conversation) -> None:
	""" Has the PC take a sister session as one of its conversations, once it has ended the process that holds its session. """
	if await only_followed(hub, conversation):
		return
	if conversation.child == "running":
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="It runs a turn: move it once done."))
	elif conversation.child and not await hub.send_runner(conversation.runner, to_runner.Promote(conversation=conversation.id)):
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="No runner is connected."))


async def on_child(hub: Hub, runner: str, message: to_hub.Child) -> None:
	""" Shows a child session a runner started in the background: its name, whether it still works,
	and its steps (`prompt`, `said`, `tool`, `reply`), the `events` that follow its `start` first ones.
	The clients are sent the new steps as they come, or told to read its history again when it was rewritten. """
	conversation_id = message.conversation
	existing = hub.store.conversation(conversation_id)
	if not conversation_id or (existing and not existing.child):
		return
	if message.state not in CHILD_STATES:
		await on_choice(hub, existing, message)
		return

	conversation = existing or Conversation(conversation_id, title=message.title.strip())
	before = (conversation.child, conversation.session)
	chosen = take_choice(conversation, message)
	conversation.runner, conversation.child = runner, message.state
	conversation.session = message.session or conversation.session
	conversation.cwd = message.cwd or conversation.cwd
	hub.store.save(conversation)
	# Measured again once its turn ends, as a session of her own is after each turn
	if before[0] == "running" != message.state:
		await hub.tell_runner(conversation, to_runner.Context(conversation=conversation_id))

	sent = hub.sent_pictures.get(conversation_id, [])
	added, rewritten = follow_child(hub.store, conversation_id, message.start, message.events, sent)
	if existing and not added and not chosen and before == (conversation.child, conversation.session):
		return
	conversation.updated = max((step["at"] for step in added), default=time.time())
	hub.store.save(conversation)

	await live_view.on_steps(hub, conversation_id, added)
	for event in [] if rewritten else added:
		fields = {key: value for key, value in event.items() if key != "kind"}
		await hub.broadcast(to_client.frame(conversation_id, event["kind"], fields))
		if event["kind"] == "reply" and hub.notifications:
			hub.notifications.on_reply(conversation_id, str(event.get("text", "")))
	await hub.broadcast(to_client.Changed(**msgspec.structs.asdict(conversation.public()), rewritten=rewritten))


async def on_choice(hub: Hub, existing: Conversation | None, message: to_hub.Child) -> None:
	""" Keeps what a sister session the clients see runs with, told alone, which leaves its place in the list. """
	if existing and take_choice(existing, message):
		hub.store.save(existing)
		await hub.broadcast(to_client.changed(existing))


def take_choice(conversation: Conversation, message: to_hub.Child) -> bool:
	""" Gives the conversation what the PC says its session runs with, when it knows, and says whether that changed. """
	before = (conversation.model, conversation.effort)
	if message.model:
		conversation.model, conversation.effort = message.model, message.effort
	return before != (conversation.model, conversation.effort)


def follow_child(
	store: Store, conversation_id: str, start: int, events: list[JsonDict], sent: list[tuple[str, list[to_runner.Picture]]],
) -> tuple[list[JsonDict], bool]:
	""" Keeps the steps of a child session that follow its `start` first ones, and gives those it added and whether it rewrote any.
	The steps the hub has are left, and from the first that differs, its own are replaced.
	A runner that tells steps after some the hub never had is ignored until it tells them all.
	A new prompt takes the pictures `sent` with it, which leave that list, or those of the same prompt it replaces,
	and a tool's result keeps its own apart. """
	kept = store.events(conversation_id, skip=max(start - 1, 0))
	if start and not kept:
		return [], False
	kept = kept[1:] if start else kept
	same = steps.shared(steps.digests(events), steps.digests(kept))

	replaced = kept[same:] if same < len(events) else []
	pictured = {event["text"]: {"images": event["images"]} for event in replaced if event["kind"] == "prompt" and event.get("images")}
	for event in replaced:
		store.delete_event(int(event["id"]))
	fresh = [{"at": time.time()} | event for event in events[same:] if event.get("kind") in runners.KEPT]
	for event in [event for event in fresh if event["kind"] == "prompt"]:
		event.update(pictured.get(event.get("text"), {}))
		if match := next((each for each in sent if str(event.get("text", "")).startswith(each[0])), None):
			sent.remove(match)
			event["images"] = [store.keep_image(image.type, image.data) for image in match[1]]

	for event in [event for event in fresh if event["kind"] == "result"]:
		event["images"] = runners.keep_pictures(store, msgspec.convert(event["images"], list[to_runner.Picture]))

	if replaced or len(fresh) > LIVE_STEPS:
		store.add_events(conversation_id, [(str(event["kind"]), fields_of(event)) for event in fresh])
		return fresh, True

	# Few steps go to the clients one by one, with the number the hub gave each
	numbers = [store.add_event(conversation_id, str(event["kind"]), fields_of(event)) for event in fresh]
	return [{**event, "id": number} for event, number in zip(fresh, numbers, strict=True)], False


def recent_steps(store: Store, runner: str) -> dict[str, list[str]]:
	""" The digests of the steps kept of the runner's sister sessions updated in the last `RECENT_S`, by their conversation's id. """
	since = time.time() - RECENT_S
	return {
		child.id: steps.digests(store.events(child.id)) for child in store.conversations()
		if child.child and child.runner == runner and child.updated > since
	}


def fields_of(event: JsonDict) -> JsonDict:
	""" What the hub keeps of a step besides its kind. """
	return {key: value for key, value in event.items() if key not in ("id", "kind")}

