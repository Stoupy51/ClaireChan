""" What a turn that ended left in its transcript, in git and in `/usage`, read on a thread of its own, as each may take seconds.
That thread only reads: the Qt thread, which owns the session, applies what it posts. """
# Imports
import time
from dataclasses import dataclass
from pathlib import Path

from clairechan.claude_code import PROBE_FLAGS, panels, transcripts
from clairechan.claude_code.usage import Spent, spent_in_transcript
from clairechan.hub_protocol.events import branch_of

# Constants
TRANSCRIPT_WAIT_S: float = 10.0
""" How long the end of a remote control turn may take to reach its transcript after its Stop hook, before it is read as it is. """
TRANSCRIPT_POLL_S: float = 0.5


# Classes
@dataclass(frozen=True)
class Read:
	""" What was read of a turn that ended. """
	folder: Path
	branch: str
	spent: Spent | None = None
	""" What the turn used, which only the remote control mode has to read in its transcript. """
	context: int = 0
	model: str = ""
	limits: dict[str, float] | None = None
	""" What the plan used of each window of its limits, from 0 to 1, when `/usage` was read. """


# Functions
def read(folder: Path, transcript: Path | None, *, limits_due: bool) -> Read:
	""" What a turn that ended in `folder` left. The remote control mode has a `transcript`, which it waits to hold the turn's end,
	and reads the plan's limits from `/usage` when they are `limits_due`: what a headless session tells on its own lines. """
	if not transcript:
		return Read(folder, branch_of(folder))

	deadline = time.monotonic() + TRANSCRIPT_WAIT_S
	while True:
		spent, context, model = spent_in_transcript(transcripts.last_turn(transcript))
		if spent.duration_ms or time.monotonic() > deadline:
			break
		time.sleep(TRANSCRIPT_POLL_S)

	branch = branch_of(folder)
	if not (limits_due and (plan := panels.plan_usage(PROBE_FLAGS))):
		return Read(folder, branch, spent, context, model)
	return Read(folder, branch, spent, context, model, {"five_hour": plan.window.percent / 100, "seven_day": plan.week.percent / 100})

