""" Where a prompt goes: the runner that holds its conversation or the one it is handed to, with its history and pictures. """
# Imports
import re
import time
import uuid
from typing import TYPE_CHECKING

import msgspec

from clairechan.claude_code import Choice
from clairechan.conversations.registry import title_of
from clairechan.hub import accounts, children, from_client, queues, to_client
from clairechan.hub.store import Conversation
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.handoff import call_notice, moved_notice
from clairechan.hub_protocol.pictures import IMAGE_CHARS, IMAGE_TYPES

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
PREFERENCE: tuple[str, ...] = ("pc", "server")
""" The runners a new conversation goes to, the first connected one: the PC when it is on, otherwise the server.
A conversation stays on its runner afterwards, connected or not, until the user moves it. """
UNPICKED: Choice = Choice()
""" The model and effort of a prompt that names neither. """
CALLERS: dict[str, str] = {"user_voice": "User", "her_voice": "Claire"}
""" Who speaks in each event a voice call leaves in the history. """
CALL_LINES: int = 60
""" The last lines of a call the session is told. """


# Functions
def place(hub: Hub, conversation: Conversation) -> str | None:
	""" The runner the conversation's next prompt goes to: the one that holds it, even away, else the preferred connected one.
	The PC also takes back from the server what the user did not put there. """
	taken_back = conversation.runner == "server" and not conversation.pinned and "pc" in hub.runners
	if conversation.runner and not taken_back:
		return conversation.runner
	return next((name for name in (*PREFERENCE, *hub.runners) if name in hub.runners), None)


async def prompt(
	hub: Hub, conversation_id: str, text: str, images: list[to_runner.Picture], picked: str = "", choice: Choice = UNPICKED,
) -> None:
	""" Sends a prompt to the runner of its conversation, with the history that a runner which cannot resume it puts before it.
	A new conversation goes to the `picked` runner when the user picked one, else to the preferred one,
	with the model and effort of `choice`. """
	conversation = hub.store.conversation(conversation_id) if conversation_id else None
	if conversation is None:
		conversation = hub.store.create(title_of(text))
		conversation.model, conversation.effort = choice.model, choice.effort
		conversation.reviewer, conversation.autocompact = choice.reviewer, choice.autocompact
		conversation.runner = picked
		# The PWA picks the server by itself while it is the only machine: only a choice between both is the user's
		conversation.pinned = picked == "server" and "pc" in hub.runners
		await hub.broadcast(to_client.changed(conversation))
	# A prompt takes the place of the one the conversation waited for its limits to send
	if conversation.resume_at:
		conversation.resume_at = 0
		hub.store.save(conversation)
		await hub.broadcast(to_client.changed(conversation))
	if conversation.child:
		await children.prompt_child(hub, conversation, text, images)
		return
	if text == to_runner.CLEAR:
		await clear(hub, conversation)
		return

	runner = place(hub, conversation)
	if runner is None:
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="No runner is connected."))
		return
	if runner not in hub.runners:
		await queues.wait_for_runner(hub, conversation, text, images)
		return

	history, previous = hub.store.handoff(conversation.id, pictures=accounts.changes_provider(hub, conversation, runner))
	moved = await hand_over(hub, conversation, runner)
	notice = hub.notices.pop(conversation.id, None)
	conversation.runner = runner
	conversation.title = conversation.title or title_of(text)
	conversation.updated = time.time()
	hub.store.save(conversation)

	pictures = fit(images)
	try:
		names = [hub.store.keep_image(picture.type, picture.data) for picture in pictures]
	except ValueError:
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="A picture could not be read."))
		return
	fields: to_client.Fields = {"text": text, **({"images": names} if names else {}), **heard(hub, text)}
	called = hub.store.steps(conversation.id, hub.store.turn_start(conversation.id).id, tuple(CALLERS), CALL_LINES)
	number = hub.store.add_event(conversation.id, "prompt", fields)
	await hub.broadcast(to_client.frame(conversation.id, "prompt", {"id": number, "at": time.time()} | fields))
	await hub.broadcast(to_client.changed(conversation))

	# What the runner is sent: the history for a session that does not resume it, or what a copy that moved left behind
	servers = [str(server) for server in notice["servers"]] if notice else []
	sent = to_runner.Prompt(
		conversation=conversation.id, session=conversation.session, account=conversation.account, cwd=conversation.cwd,
		title=conversation.title, text=call_notice([(CALLERS[line.kind], line.text) for line in called]) + text,
		history=history, images=previous + pictures, moved=moved,
		model=conversation.model, effort=conversation.effort, reviewer=conversation.reviewer, autocompact=conversation.autocompact,
		notice=moved_notice(str(notice["from"]), runner, str(notice["folder"]), servers) if notice else msgspec.UNSET,
		account_picked=conversation.account_picked,
	)
	if await hub.send_runner(runner, sent):
		hub.busy[conversation.id] = runner


async def clear(hub: Hub, conversation: Conversation) -> None:
	""" Starts a conversation's context afresh: its agent stops and its next prompt starts with no history. """
	if conversation.runner and conversation.runner not in hub.runners:
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="Its machine is out of reach: clear it once back."))
		return

	# An empty session would resume the transcript of the conversation's own id, so the new one is a fresh uuid
	left: to_client.Fields = {"session": conversation.session}
	conversation.session = str(uuid.uuid4())
	hub.store.save(conversation)
	hub.contexts.pop(conversation.id, None)
	number = hub.store.add_event(conversation.id, "cleared", left)
	await hub.broadcast(to_client.frame(conversation.id, "cleared", {"id": number, "at": time.time()} | left))
	await hub.broadcast(to_client.changed(conversation))
	await restart(hub, conversation)


async def unclear(hub: Hub, conversation: Conversation) -> None:
	""" Takes back the last clear of context while nothing followed it: the conversation resumes the session it left. """
	if conversation.runner and conversation.runner not in hub.runners:
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="Its machine is out of reach: undo once back."))
		return
	if not (cleared := hub.store.undoable_clear(conversation.id)):
		return

	number, conversation.session = cleared
	hub.store.save(conversation)
	hub.store.delete_event(number)
	await hub.broadcast(msgspec.structs.replace(to_client.changed(conversation), rewritten=True))
	await restart(hub, conversation)


async def restart(hub: Hub, conversation: Conversation) -> None:
	""" Has its machine drop the conversation's agent, its next prompt going to the session it now names. """
	await hub.tell_runner(conversation, to_runner.Prompt(
		conversation=conversation.id, session=conversation.session, title=conversation.title, text=to_runner.CLEAR,
	))


def heard(hub: Hub, prompt: str) -> to_client.Fields:
	""" What Parakeet wrote of a prompt said to the phone that Haiku corrected, as the `heard` field of its event. """
	heard = heard_as(prompt) if callable(heard_as := getattr(hub.ears, "heard_as", None)) else ""
	return {"heard": heard} if heard else {}


async def hand_over(hub: Hub, conversation: Conversation, runner: str) -> bool:
	""" Whether the conversation leaves the runner that held it for `runner`, which then forgets it and starts afresh. """
	if not conversation.runner or conversation.runner == runner:
		return False
	carried = await carry(hub, conversation, runner)
	conversation.pinned = False
	return not carried


async def move(hub: Hub, conversation: Conversation, runner: str) -> None:
	""" Hands a conversation that runs nothing to another machine, which starts a session told its history at its next prompt,
	or at once with the prompts that waited for the machine it leaves. The machine that held it forgets it,
	so that coming back there later starts afresh too. """
	if conversation.runner == runner or runner not in hub.runners:
		return
	if conversation.id in hub.busy:
		await hub.broadcast(to_client.Error(conversation=conversation.id, text="It runs a turn: move it once done."))
		return
	await carry(hub, conversation, runner)
	conversation.runner, conversation.resume_at = runner, 0
	conversation.pinned = runner == "server"
	hub.store.save(conversation)
	await hub.broadcast(to_client.changed(conversation))
	await queues.release(hub, conversation.id)


async def carry(hub: Hub, conversation: Conversation, runner: str) -> bool:
	""" Hands a conversation to `runner`: with the copy of its session, which that machine then resumes whole,
	told what did not follow it, or else without, that machine starting a session told its history.
	The machine that held it forgets it. Says whether the copy went. """
	cwd = moved_folder(conversation.cwd, runner)
	moved = await hub.copying.carry(conversation, runner, cwd)
	await hub.tell_runner(conversation, to_runner.Forget(conversation=conversation.id))
	conversation.cwd, conversation.session = cwd, str(moved["session"]) if moved else ""
	if moved:
		hub.notices[conversation.id] = moved
	fields: to_client.Fields = {
		**(moved or {"from": conversation.runner, "runner": runner, "folder": cwd, "servers": []}), "whole": bool(moved),
	}
	number = hub.store.add_event(conversation.id, "moved", fields)
	await hub.broadcast(to_client.frame(conversation.id, "moved", {"id": number} | fields))
	return moved is not None


async def choose_model(hub: Hub, conversation: Conversation, message: from_client.Model) -> None:
	""" Each prompt carries the saved choice. Only an idle runner can apply it immediately, but an account picked or let go of
	during a turn is told at once: it decides where the turn goes on if it hits its limits. """
	# A sister session's machine tells the account it runs on once it went there
	account, model = (message.account, message.model) if conversation.child else accounts.switch(hub, conversation, message)
	choice = Choice.offered(model, message.effort, message.reviewer, message.autocompact)
	conversation.model, conversation.effort = choice.model, choice.effort
	conversation.reviewer, conversation.autocompact = choice.reviewer, choice.autocompact
	hub.store.save(conversation)

	if busy := conversation.id in hub.busy:
		hub.after_turn.add(conversation.id)
	if account or message.release or not busy:
		await hub.tell_runner(conversation, to_runner.Model(
			conversation=conversation.id, model=choice.model, effort=choice.effort, reviewer=choice.reviewer,
			autocompact=choice.autocompact, account=account, release=message.release,
		))
	await hub.broadcast(to_client.changed(conversation))


def moved_folder(cwd: str, runner: str) -> str:
	r""" The folder a conversation works in once moved to `runner`: a drive of Windows and WSL's `/mnt` are the same folders,
	any other folder means nothing on another machine, which then works in her own.

	>>> moved_folder("D:/dev/site", "wsl"), moved_folder("/mnt/d/dev/site", "pc"), moved_folder("D:\\dev\\site", "pc")
	('/mnt/d/dev/site', 'D:/dev/site', 'D:/dev/site')
	>>> moved_folder("D:/dev/site", "server"), moved_folder("/home/me/site", "pc")
	('', '')
	"""
	folder = cwd.replace("\\", "/")
	drive = re.match(r"^([A-Za-z]):/(.*)$", folder)
	mounted = re.match(r"^/mnt/([a-z])/(.*)$", folder)

	if runner == "wsl" and drive:
		return f"/mnt/{drive[1].lower()}/{drive[2]}"
	if runner == "wsl" and mounted:
		return folder

	if runner == "pc" and mounted:
		return f"{mounted[1].upper()}:/{mounted[2]}"
	if runner == "pc" and drive:
		return folder
	return ""


def fit(pictures: list[to_runner.Picture]) -> list[to_runner.Picture]:
	""" The pictures the hub keeps of those it is given: all those of a type it serves and at most `IMAGE_CHARS` long.

	>>> png, tiff = to_runner.Picture(type="image/png", data="iVBO"), to_runner.Picture(type="image/tiff", data="SUkq")
	>>> len(fit([png] * 9 + [tiff]))
	9
	"""
	return [picture for picture in pictures if picture.type in IMAGE_TYPES and len(picture.data) <= IMAGE_CHARS]

