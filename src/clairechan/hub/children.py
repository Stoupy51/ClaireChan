""" The sister sessions a runner started in the background, which the clients see among the conversations. """
# Imports
import time
from typing import TYPE_CHECKING

import msgspec
from stouputils.typing import JsonDict

from clairechan.hub import accounts, from_client, live_view, placement, queues, runners, to_client
from clairechan.hub.store import CHILD_STATES, UNTOLD, Conversation, Store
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
async def prompt_child(hub: Hub, conversation: Conversation, text: str, images: list[to_runner.Picture]) -> None:
	""" Has the runner type the message into a sister session.
	Nothing is kept here: it comes back with the child's steps, once typed, and takes its pictures then. """
	if conversation.runner not in hub.runners:
		await queues.wait_for_runner(hub, conversation, text, images)
		return
	pictures = placement.fit(images)
	typed = to_runner.ChildPrompt(conversation=conversation.id, text=text, images=pictures)
	if not await hub.send_runner(conversation.runner, typed):
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="No runner is connected."))
	elif pictures:
		hub.sent_pictures.setdefault(conversation.id, []).append((f"{text} {PICTURES}".lstrip(), pictures))


async def promote(hub: Hub, conversation: Conversation) -> None:
	""" Has its machine make a sister session one of its conversations, once it has ended the process that holds its session,
	and a conversation a sister session, started on its session. Neither changes while it runs a turn. """
	problem = ""
	if conversation.child == "running" or conversation.id in hub.busy:
		problem = "It runs a turn: move it once done."
	elif not conversation.child and (not conversation.session or accounts.is_codex(hub, conversation)):
		problem = "Only a conversation that ran a turn on a Claude account becomes a sister session."
	elif not await hub.send_runner(conversation.runner, to_runner.Promote(conversation=conversation.id)):
		problem = "No runner is connected."
	if problem:
		hub.once_released.pop(conversation.id, None)
		await hub.broadcast(to_client.Error(conversation=conversation.id, text=problem))


async def leaves(hub: Hub, conversation: Conversation, message: from_client.Move | from_client.Model) -> bool:
	""" Whether what the user asks takes a sister session to where Claude Code's background sessions do not follow it,
	another machine or a ChatGPT account. It is then made a conversation first, and asked the same once it is one. """
	offered = hub.accounts.get(conversation.runner)
	if isinstance(message, from_client.Move):
		away = message.runner != conversation.runner and message.runner in hub.runners
	else:
		away = bool(offered and message.account in offered.models)
	if not conversation.child or not away:
		return False
	hub.once_released[conversation.id] = message
	await promote(hub, conversation)
	return True


async def once_released(hub: Hub, conversation: Conversation) -> None:
	""" Does what `leaves` kept of a sister session, now a conversation. """
	match hub.once_released.pop(conversation.id, None):
		case from_client.Move(runner=runner):
			await placement.move(hub, conversation, runner)
		case from_client.Model() as choice:
			await placement.choose_model(hub, conversation, choice)
		case None:
			pass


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


async def follow_asks(hub: Hub, runner: str, message: to_hub.Child) -> None:
	""" Asks the clients the requests a sister session waits on, as those of a conversation, and closes those that wait no more:
	answered anywhere, or lost with its process. """
	conversation = hub.store.conversation(message.conversation)
	asked = message.asked if message.state == "running" else []
	if asked is None or not conversation or not conversation.child or message.state not in CHILD_STATES:
		return

	waiting = {step.request for step in hub.store.open_asks(conversation.id, hub.store.made_sister(conversation.id))}
	for request in waiting - {each.request for each in asked}:
		await runners.on_event(hub, runner, conversation.id, to_hub.Answered(request=request))
	for each in asked:
		if each.request not in waiting:
			await runners.on_event(hub, runner, conversation.id, each)


async def on_made(hub: Hub, runner: str, message: to_hub.Child) -> None:
	""" Lists as a sister session a conversation its machine made one. Its history stays, and its steps follow from here. """
	conversation = hub.store.conversation(message.conversation)
	if not conversation or conversation.child:
		return
	conversation.runner, conversation.child, conversation.updated = runner, "done", time.time()
	conversation.session = message.session or conversation.session
	hub.store.save(conversation)
	number = hub.store.add_event(conversation.id, "sister", {})
	await hub.broadcast(to_client.frame(conversation.id, "sister", {"id": number, "at": conversation.updated}))
	await hub.broadcast(to_client.changed(conversation))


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
	kept = store.events(conversation_id, after=store.made_sister(conversation_id), skip=max(start - 1, 0), without=UNTOLD)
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
		child.id: steps.digests(store.events(child.id, after=store.made_sister(child.id), without=UNTOLD))
		for child in store.conversations() if child.child and child.runner == runner and child.updated > since
	}


def fields_of(event: JsonDict) -> JsonDict:
	""" What the hub keeps of a step besides its kind. """
	return {key: value for key, value in event.items() if key not in ("id", "kind")}

