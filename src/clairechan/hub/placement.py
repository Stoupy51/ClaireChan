""" Where a prompt goes: the runner that holds its conversation or the one it is handed to, with its history and pictures. """
# Imports
import re
import time
from typing import TYPE_CHECKING

import msgspec
from stouputils.typing import JsonDict

from clairechan.claude_code import Choice
from clairechan.conversations.registry import title_of
from clairechan.hub import children, queues
from clairechan.hub.store import IMAGE_TYPES, Conversation
from clairechan.hub_protocol import to_runner
from clairechan.hub_protocol.handoff import moved_notice

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
PREFERENCE: tuple[str, ...] = ("pc", "server")
""" The runners a new conversation goes to, the first connected one: the PC when it is on, otherwise the server.
A conversation stays on its runner afterwards, connected or not, until the user moves it. """
UNPICKED: Choice = Choice()
""" The model and effort of a prompt that names neither. """
IMAGES: int = 4
""" The most pictures a prompt or a tool's result carries. """
IMAGE_CHARS: int = 8_000_000
""" The largest picture a prompt carries, in base64: about 6 MB, far above the ones the PWA shrinks before sending. """


# Functions
def place(hub: Hub, conversation: Conversation) -> str | None:
	""" The runner the conversation's next prompt goes to: the one that holds it, even away, else the preferred connected one.
	The PC also takes back from the server what the user did not put there. """
	taken_back = conversation.runner == "server" and not conversation.pinned and "pc" in hub.runners
	if conversation.runner and not taken_back:
		return conversation.runner
	return next((name for name in (*PREFERENCE, *hub.runners) if name in hub.runners), None)


async def prompt(
	hub: Hub, conversation_id: str, text: str, images: list[JsonDict] | None = None, picked: str = "", choice: Choice = UNPICKED,
) -> None:
	""" Sends a prompt to the runner of its conversation, with the history that a runner which cannot resume it puts before it.
	A new conversation goes to the `picked` runner when the user picked one, else to the preferred one,
	with the model and effort of `choice`. """
	conversation = hub.store.conversation(conversation_id) if conversation_id else None
	if conversation is None:
		conversation = hub.store.create(title_of(text))
		conversation.model, conversation.effort = choice.model, choice.effort
		conversation.runner = picked
		# The PWA picks the server by itself while it is the only machine: only a choice between both is the user's
		conversation.pinned = picked == "server" and "pc" in hub.runners
		await hub.broadcast({"kind": "conversation", **conversation.public()})
	if conversation.child:
		await children.prompt_child(hub, conversation, text, images or [])
		return

	runner = place(hub, conversation)
	if runner is None:
		await hub.broadcast({"kind": "error", "conversation": conversation.id, "text": "No runner is connected."})
		return
	if runner not in hub.runners:
		await queues.wait_for_runner(hub, conversation, text, images or [])
		return

	history = hub.store.handoff(conversation.id)
	moved = await hand_over(hub, conversation, runner)
	notice = hub.notices.pop(conversation.id, None)
	conversation.runner = runner
	conversation.title = conversation.title or title_of(text)
	conversation.updated = time.time()
	hub.store.save(conversation)

	pictures = readable(images or [])
	try:
		names = [hub.store.keep_image(picture.type, picture.data) for picture in pictures]
	except ValueError:
		await hub.broadcast({"kind": "error", "conversation": conversation.id, "text": "A picture could not be read."})
		return
	fields: JsonDict = ({"text": text, "images": names} if names else {"text": text}) | heard(hub, text)
	number = hub.store.add_event(conversation.id, "prompt", fields)
	event = {"kind": "event", "conversation": conversation.id, "id": number, "type": "prompt", "at": time.time()}
	await hub.broadcast(event | fields)
	await hub.broadcast({"kind": "conversation", **conversation.public()})

	# What the runner is sent: the history for a session that does not resume it, or what a copy that moved left behind
	servers = [str(server) for server in notice["servers"]] if notice else []
	sent = to_runner.Prompt(
		conversation=conversation.id, session=conversation.session, account=conversation.account, cwd=conversation.cwd,
		title=conversation.title, text=text, history=history, images=pictures, moved=moved,
		model=conversation.model, effort=conversation.effort,
		notice=moved_notice(str(notice["from"]), runner, str(notice["folder"]), servers) if notice else msgspec.UNSET,
	)
	if await hub.send_runner(runner, sent):
		hub.busy[conversation.id] = runner


def heard(hub: Hub, prompt: str) -> JsonDict:
	""" What Whisper wrote of a prompt said to the phone that Haiku corrected, as the `heard` field of its event. """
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
		await hub.broadcast({"kind": "error", "conversation": conversation.id, "text": "It runs a turn: move it once done."})
		return
	await carry(hub, conversation, runner)
	conversation.runner = runner
	conversation.pinned = runner == "server"
	hub.store.save(conversation)
	await hub.broadcast({"kind": "conversation", **conversation.public()})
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
	fields = {**(moved or {"from": conversation.runner, "runner": runner, "folder": cwd, "servers": []}), "whole": bool(moved)}
	number = hub.store.add_event(conversation.id, "moved", fields)
	await hub.broadcast({"kind": "event", "conversation": conversation.id, "id": number, "type": "moved", **fields})
	return moved is not None


async def choose_model(hub: Hub, conversation: Conversation, message: JsonDict) -> None:
	""" Keeps the model and effort the user picked for a conversation, which its next turn runs with.
	A conversation that runs a turn keeps its own, the clients told so again. """
	if conversation.id not in hub.busy:
		choice = Choice.of(message)
		conversation.model, conversation.effort = choice.model, choice.effort
		hub.store.save(conversation)
		await hub.tell_runner(conversation, to_runner.Model(conversation=conversation.id, model=choice.model, effort=choice.effort))
	await hub.broadcast({"kind": "conversation", **conversation.public()})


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


def readable(images: list[JsonDict]) -> list[to_runner.Picture]:
	""" The pictures the hub keeps of those a client gives it: see `fit`.

	>>> [image.type for image in readable([{"type": "image/png", "data": "iVBO"}, {"type": "image/tiff", "data": "SUkq"}])]
	['image/png']
	"""
	return fit([to_runner.Picture(type=str(image.get("type")), data=str(image.get("data"))) for image in images[:IMAGES]])


def fit(pictures: list[to_runner.Picture]) -> list[to_runner.Picture]:
	""" The pictures the hub keeps of those it is given: the first `IMAGES`, of a type it serves and at most `IMAGE_CHARS` long. """
	return [picture for picture in pictures[:IMAGES] if picture.type in IMAGE_TYPES and len(picture.data) <= IMAGE_CHARS]

