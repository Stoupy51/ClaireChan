""" What a remote control session tells of its turns: its hooks give the tool calls, texts and replies, and what a turn that ended
left in its transcript, in git and in `/usage` is read on a thread of its own, as each may take seconds. That thread only reads:
the Qt thread, which owns the session, applies what it posts. """
# Imports
import math
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from clairechan.app.sessions.session import Session
from clairechan.claude_code import PROBE_FLAGS, hooks, panels, transcripts
from clairechan.claude_code.usage import Spent, spent_in_transcript
from clairechan.conversations.accounts import Account
from clairechan.engines.engine import Told
from clairechan.hub_protocol import to_hub
from clairechan.hub_protocol.events import COMPACTED, branch_of, outcome_of, place_of, shortened, usage_of

# Constants
TRANSCRIPT_WAIT_S: float = 10.0
""" How long the end of a remote control turn may take to reach its transcript after its Stop hook, before it is read as it is. """
TRANSCRIPT_POLL_S: float = 0.5
LIMITS_EVERY_S: float = 120.0
""" How long the plan's limits read from `/usage` stay current, each read starting a `claude` for a few seconds. """
LIMITS_READ: dict[str, float] = {}
""" When each account's limits were last read from `/usage`, in `time.monotonic` seconds, by its name: its sessions share them. """


# Classes
@dataclass(frozen=True)
class Read:
	""" What was read of a turn that ended. """
	folder: Path
	branch: str
	spent: Spent
	context: int
	model: str
	effort: str
	""" What the turn ran with, empty when Claude Code did not write it. """
	limits: panels.PlanUsage | None = None
	""" The plan's limits when `/usage` was read. """


# Functions
def told_by(event: hooks.Event, saying: dict[str, str]) -> Told | None:
	""" What a hook tells the hub of a turn: a tool call and its outcome, a text she wrote between two tool calls, a reply,
	a failure or a `/compact` asked for. A text is told once its last piece came, `saying` keeping the pieces before. """
	match event:
		case hooks.PreToolUse(tool_name=tool, tool_input=tool_input, tool_use_id=use):
			return to_hub.Tool(tool=tool, input=shortened(tool_input), use=use)
		case hooks.PostToolUse() | hooks.PostToolUseFailure() if result := hooks.result_of(event):
			return outcome_of(result)
		case hooks.MessageDisplay():
			text = saying.pop(event.message_id, "") + event.delta
			if not event.final:
				saying[event.message_id] = text
			return to_hub.Said(text=text.strip()) if event.final and text.strip() else None
		case hooks.Stop():
			return to_hub.Reply(text=event.last_assistant_message or "")
		case hooks.StopFailure(error=error):
			return to_hub.Failed(text=error)
		# A /compact asked for is no turn of the model: no hook but this one ends it
		case hooks.PostCompact(trigger=trigger) if trigger != "auto":
			return to_hub.Reply(text=COMPACTED)
		case _:
			# The prompt, which the bridge tells, and what the hub does not follow: the agents, the compactions by Claude Code itself,
			# the permission dialogs and a tool call that returned nothing to show
			return None


def limits_due(account: Account) -> bool:
	""" Whether the plan's limits are read from `/usage` for a turn of this account, at most each `LIMITS_EVERY_S`. """
	# `/usage` reads the account Claude Code signs in with by default
	if account.config or time.monotonic() - LIMITS_READ.get(account.name, -math.inf) < LIMITS_EVERY_S:
		return False
	LIMITS_READ[account.name] = time.monotonic()
	return True


def read(folder: Path, transcript: Path, *, limits_due: bool) -> Read:
	""" What a turn that ended in `folder` left: its use, read in the `transcript` once it holds the turn's end,
	and the plan's limits from `/usage` when they are `limits_due`. """
	deadline = time.monotonic() + TRANSCRIPT_WAIT_S
	while True:
		spent, context, model, effort = spent_in_transcript(transcripts.last_turn(transcript))
		if spent.duration_ms or time.monotonic() > deadline:
			break
		time.sleep(TRANSCRIPT_POLL_S)

	return Read(folder, branch_of(folder), spent, context, model, effort, panels.plan_usage(PROBE_FLAGS) if limits_due else None)


def tell_limits(session: Session) -> None:
	""" Has a session tell the plan's limits, read from `/usage`, during a turn that has not ended yet. """
	if plan := panels.plan_usage(PROBE_FLAGS):
		session.happened.emit(session, plan_limits(plan, session.account.name))


def plan_limits(plan: panels.PlanUsage, account: str) -> to_hub.Limits:
	windows = {"five_hour": plan.window, "seven_day": plan.week}
	used = {name: limit.percent / 100 for name, limit in windows.items()}
	now = datetime.now()
	resets = {name: at for name, limit in windows.items() if (at := limit.reset_at(now))}
	return to_hub.Limits(used=used, allowed=max(used.values()) < 1, account=account, resets=resets)


def told_after(read: Read, context: int, model: str, level: str, account: str) -> list[Told]:
	""" What the hub is told of a turn once it was read: what it used, where it ended and the plan's limits.
	`context` is what the conversation holds now, `model` and `level` what the session runs with. """
	told: list[Told] = [usage_of(read.spent, context, model, account), place_of(read.folder, read.branch, model, level)]
	if read.limits:
		told.append(plan_limits(read.limits, account))
	return told

