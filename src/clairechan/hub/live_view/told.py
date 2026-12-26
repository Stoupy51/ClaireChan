""" The live view as a session reads it, by the tool `live_sessions`: which sessions work, on what, and how far each is. """
# Imports
import time
from typing import TYPE_CHECKING

import msgspec

from clairechan.hub.live_view import MOMENT_CHARS, RECENT_S, Session, asked_for, sessions
from clairechan.hub.store import Conversation
from clairechan.hub_protocol.shell_tasks import Planned

if TYPE_CHECKING:
	from clairechan.hub.server import Hub


# Functions
def listing(hub: Hub) -> str:
	""" A paragraph per session of the view, the ones whose turn started last first. """
	now, names = time.time(), hub.machine_names()
	paragraphs: list[str] = []
	for conversation, each in sorted(sessions(hub, now - RECENT_S), key=lambda pair: -pair[1].since):
		running = conversation.id in hub.busy or conversation.child == "running"
		state = state_of(each, now) if running or each.ended else f"stopped {(now - conversation.updated) / 60:.0f} min ago"
		paragraphs.append(paragraph(hub, conversation, each, f"{state}, on {names.get(conversation.runner, conversation.runner)}"))
	return "\n".join(paragraphs) or "No session works or ended a turn lately."


def paragraph(hub: Hub, conversation: Conversation, each: Session, state: str) -> str:
	""" What a session reads of another: its state, then its model, its idea, its steps and what it did last. """
	lines = [f"{conversation.title or 'Untitled'} [{conversation.id}]: {state}"]
	if conversation.model:
		lines[0] += f", {conversation.model}"
	if each.work:
		lines.append(f"works on: {' > '.join(each.work.path)}")

	known = hub.live.get(conversation.id)
	if plan := (known.plan if known else []) or (each.work.tasks if each.work else []):
		lines.append(progress_of(plan))
	if each.steps:
		lines.append(f"last call: {each.steps[-1].tool} {msgspec.json.encode(each.steps[-1].input).decode()[:MOMENT_CHARS]}")
	if each.said:
		lines.append(f"last said: {each.said[:MOMENT_CHARS]}")
	return "\n  ".join(line.replace("\n", " ") for line in lines)


def progress_of(plan: list[Planned]) -> str:
	""" How far a session's steps are, with the one it is at.

	>>> progress_of([Planned(subject="Read", status="completed"), Planned(subject="Write", status="in_progress", doing="Writing")])
	'steps: 1 of 2 done, now: Writing'
	"""
	doing = next((step.doing or step.subject for step in plan if step.status == "in_progress"), "")
	return f"steps: {sum(step.status == 'completed' for step in plan)} of {len(plan)} done" + (f", now: {doing}" if doing else "")


def state_of(each: Session, now: float) -> str:
	""" Whether a session works, waits for the user or ended its turn, and since when.

	>>> from clairechan.hub.store.turns import Step
	>>> state_of(Session(conversation="c1", since=1000, ended=Step(kind="failed", at=1060, text="Stopped.")), 1180)
	'failed 2 min ago: Stopped.'
	>>> state_of(Session(conversation="c1", since=1000), 1180), state_of(Session(conversation="just started"), 1180)
	('works for 3 min', 'works')
	"""
	if each.asked:
		return f"waits for the user's answer: {asked_for(each.asked)}"
	if each.ended is None:
		return f"works for {(now - each.since) / 60:.0f} min" if each.since else "works"
	ago = f"{(now - each.ended.at) / 60:.0f} min ago"
	return f"done {ago}" if each.ended.kind == "reply" else f"failed {ago}: {each.ended.text}"

