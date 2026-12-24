""" The live view: the sessions that work or just did, how far the turn of each is, the idea of a mind map it works on
and what happened lately, read on demand from the conversations' histories. `told.py` words it for a session that asks.

A session says its idea itself, by the tool `map_work`. That call names no conversation, so the hub learns whose it is
from the tool call the session's machine tells, and the user corrects it from the page.
"""
# Imports
import re
import time
from collections.abc import Callable, Iterable, Mapping
from typing import TYPE_CHECKING

import msgspec
from fastapi import FastAPI, Response
from fastapi.responses import JSONResponse
from starlette.requests import HTTPConnection

from clairechan.hub import to_client
from clairechan.hub.store import Conversation, Device
from clairechan.hub.store.maps import Tree
from clairechan.hub.store.turns import Step
from clairechan.hub.store.works import Work
from clairechan.hub_protocol.session_messages import SENDERS, received
from clairechan.hub_protocol.shell_tasks import Planned

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
RECENT_S: float = 12 * 3600
""" How long a session whose turn ended stays in the view. """
TIMELINE_S: float = 12 * 3600
""" How far back the view tells what happened. """
TIMELINE: int = 80
""" How many of the last things that happened the view tells. """
LAST_STEPS: int = 6
""" How many of its last tool calls a session shows. """
TEXT_CHARS: int = 600
""" The most the view carries of what a session said. """
MOMENT_CHARS: int = 240
""" The most a moment of the timeline carries of its text. """
WORK_TOOL: re.Pattern[str] = re.compile(r"(?:__|\.)map_work$")
""" The tool a session says its idea by, as Claude Code, then Codex, name it. """
DREAM_TOOL: re.Pattern[str] = re.compile(r"(?:__|\.)dream_digest$")
""" The tool a dream starts by. """
DREAM_START: int = 5
""" How many first tool calls a dream's digest is among: a session may look up its tools before it uses one. """
MOMENTS: dict[str, str] = {"prompt": "started", "asked": "asked", "reply": "ended", "failed": "failed", "died": "failed"}
""" What the timeline calls each event the store gives it. """
TASKS: dict[str, str] = {"todo": "pending", "done": "completed"}
""" The state of a session's step that each state of an idea's task stands for. """


# Classes
class Linked(msgspec.Struct, frozen=True):
	""" The idea a session works on, as the view names it. """
	map: str
	idea: str
	path: list[str]
	""" The titles from the map's root down to the idea. """
	tasks: list[Planned]
	""" The tasks of the idea's branch, which tell how far a session that keeps no list of its own is. """


class Session(msgspec.Struct, frozen=True, omit_defaults=True):
	""" How far the last turn of a conversation is. """
	conversation: str
	since: float = 0
	""" When its turn started, in seconds since 1970, 0 when its history holds no prompt. """
	tools: int = 0
	""" How many tools the turn called. """
	steps: list[Step] = []
	""" Its last tool calls, oldest first. A dream gives them all, with what it said between them: they tell its stages. """
	said: str = ""
	""" The start of what it last said. """
	ended: Step | None = None
	""" The reply or the failure that ended the turn, None while it runs. """
	asked: Step | None = None
	""" The request that waits for the user's answer. """
	work: Linked | None = None
	dream: bool = False


class Moment(msgspec.Struct, frozen=True, omit_defaults=True):
	""" Something that happened in a session, as the timeline tells it. """
	id: int
	""" The number of the event that holds it. """
	at: float
	kind: str
	""" `started`, `asked`, `ended`, `failed`, or `message` for what a session wrote to another. """
	conversation: str
	""" The session it happened in, the sender of a message, empty for a session the hub does not have. """
	text: str = ""
	name: str = ""
	""" The name of a message's sender. """
	to: str = ""
	""" The conversation a message went to, empty for a session the hub does not have. """
	to_name: str = ""
	refused: str = ""
	""" Why a message did not leave. """


class View(msgspec.Struct, frozen=True):
	sessions: list[Session]
	moments: list[Moment]
	""" Oldest first. """


# Functions
def read(hub: Hub) -> View:
	""" The sessions that run a turn or ended one in the last `RECENT_S`, and what happened in the last `TIMELINE_S`. """
	now = time.time()
	return View(sessions=[each for _, each in sessions(hub, now - RECENT_S)], moments=moments(hub, now - TIMELINE_S))


def sessions(hub: Hub, since: float) -> list[tuple[Conversation, Session]]:
	""" The conversations that run a turn or ended one since `since`, each with how far its last turn is. """
	works, trees = hub.store.works(), dict[str, Tree | None]()
	shown = sorted({*hub.busy, *hub.store.active(since)})
	return [
		(conversation, session(hub, conversation, linked(hub, works[conversation.id], trees) if conversation.id in works else None))
		for conversation in map(hub.store.conversation, shown) if conversation
	]


def session(hub: Hub, conversation: Conversation, work: Linked | None) -> Session:
	store, name = hub.store, conversation.id
	start = store.turn_start(name)
	dream = any(DREAM_TOOL.search(tool) for tool in store.first_tools(name, start.id, DREAM_START))
	steps = store.steps(name, start.id, ("tool", "said") if dream else ("tool",), -1 if dream else LAST_STEPS)
	last = store.steps(name, start.id, ("tool", "said", "reply", "failed", "died"), 1)
	said = store.steps(name, start.id, ("said", "reply"), 1)

	# A request that no answer followed waits only while its turn runs
	asks = store.steps(name, start.id, ("asked", "answered", "expired")) if name in hub.busy else []
	closed = {step.request for step in asks if step.kind != "asked"}
	return Session(
		conversation=name, since=start.at, tools=store.tool_calls(name, start.id), steps=[shortened(step) for step in steps],
		said=said[0].text[:TEXT_CHARS] if said else "",
		ended=next((shortened(step) for step in last if step.kind not in ("tool", "said")), None),
		asked=next((step for step in reversed(asks) if step.kind == "asked" and step.request not in closed), None),
		work=work, dream=dream,
	)


def shortened(step: Step) -> Step:
	return msgspec.structs.replace(step, text=step.text[:TEXT_CHARS])


def linked(hub: Hub, work: Work, trees: dict[str, Tree | None]) -> Linked | None:
	""" The idea a conversation works on, None when its map or the idea is gone. `trees` keeps the maps read for one view. """
	if work.map not in trees:
		mind_map = hub.store.mind_map(work.map)
		trees[work.map] = Tree.of(mind_map.ideas) if mind_map else None
	tree = trees[work.map]
	if tree is None or work.idea not in tree.ideas:
		return None
	tasks = [
		Planned(subject=idea.title, status=TASKS[idea.task])
		for idea in map(tree.ideas.__getitem__, tree.branch(work.idea)) if idea.task
	]
	return Linked(map=work.map, idea=work.idea, path=path_of(tree, work.idea), tasks=tasks)


def path_of(tree: Tree, idea: str) -> list[str]:
	""" The titles from a map's root down to one of its ideas.

	Raises:
		ValueError: The map has no such idea.
	"""
	return [tree.ideas[each].title for each in tree.lineage(idea)][::-1]


def moments(hub: Hub, since: float) -> list[Moment]:
	""" The last things that happened since `since`, oldest first: the sessions that started, those that asked something
	or ended a turn, and what they wrote to one another. """
	told = [
		Moment(
			id=step.id, at=step.at, kind=MOMENTS[step.kind], conversation=step.conversation,
			text=(step.text or asked_for(step))[:MOMENT_CHARS],
		)
		for step in hub.store.moments(since, TIMELINE)
	]
	# Read through the whole history, so only once a step that may hold a message came
	if hub.written is None:
		hub.written = hub.store.session_messages()
	written = [
		Moment(
			id=message.event, at=message.at, kind="message", conversation=message.sender, text=message.text[:MOMENT_CHARS],
			name=message.sender_name, to=message.receiver, to_name=message.receiver_name, refused=message.refused,
		)
		for message in hub.written if message.at >= since
	]
	return sorted(told + written, key=lambda moment: moment.at)[-TIMELINE:]


def asked_for(step: Step) -> str:
	""" What a request asks the user, in a line: its first question, else what the tool it waits to use would do.

	>>> from clairechan.hub.store.turns import Asking
	>>> asked_for(Step(tool="Bash", detail=Asking(tool="Run a command", subtitle="Clean the build")))
	'Run a command: Clean the build'
	"""
	if step.detail.questions:
		return step.detail.questions[0].question
	return ": ".join(filter(None, (step.detail.tool or step.tool, step.detail.subtitle)))


async def on_steps(hub: Hub, conversation_id: str, steps: Iterable[Mapping[str, object]]) -> None:
	""" Follows the steps a machine told of a conversation: a call of `map_work` says the idea its session works on,
	and a step that holds a message between sessions, or why one did not leave, has them read again. """
	for step in steps:
		match step:
			case {"tool": str(tool), "input": {"map": str(map_id), "idea": str(idea)}} if WORK_TOOL.search(tool):
				await link(hub, conversation_id, map_id, idea)
			case {"tool": str(tool)} if tool in SENDERS:
				hub.written = None
			case {"kind": "prompt", "text": str(text)} if received(text):
				hub.written = None
			case {"kind": "result", "failed": True}:
				hub.written = None
			case _:
				pass


async def link(hub: Hub, conversation_id: str, map_id: str, idea: str) -> None:
	""" Has a conversation work on an idea, on none when `map_id` is empty, and tells the clients.
	An idea no map has is ignored. """
	if not map_id:
		hub.store.forget_work(conversation_id)
	elif (mind_map := hub.store.mind_map(map_id)) and any(each.id == idea for each in mind_map.ideas):
		hub.store.set_work(conversation_id, map_id, idea)
	else:
		return
	await hub.broadcast(to_client.Working(conversation=conversation_id, map=map_id, idea=idea))


def add_live_view(app: FastAPI, authorize: Callable[[HTTPConnection, str], Device | None], hub: Hub) -> None:
	""" Serves the view, which the page reads when it opens it and each time a turn starts, asks something or ends. """
	@app.get("/api/live")
	async def live(connection: HTTPConnection) -> Response:
		if not authorize(connection, "client"):
			return JSONResponse({"error": "unauthorized"}, status_code=401)
		return Response(msgspec.json.encode(read(hub)), media_type="application/json", headers={"Cache-Control": "no-store"})

