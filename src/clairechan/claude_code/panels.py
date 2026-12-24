""" The plan's limits and the `/context` panel, which a fresh `claude` tells in about 2 s without a model call. """
# Imports
import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

import msgspec

from clairechan.claude_code import HOME, NO_WINDOW, run

# Constants
PANEL_S: int = 90
""" How long `claude` has to answer: the low priority of the probes starves it while a game keeps the processor busy. """
ASK_LIMITS: str = json.dumps({
	"type": "control_request", "request_id": "limits", "request": {"subtype": "get_usage", "skip_behaviors": True},
}) + "\n"
""" Asks for the limits without what contributes to them, for which `/usage` reads every transcript of the week, gigabytes of them. """
CONTEXT: re.Pattern[str] = re.compile(r"\*\*Model:\*\* (?P<model>\S+)\s+\*\*Tokens:\*\* (?P<tokens>[^\n]*?)\s*\n")
""" The model and the size of the conversation `/context` prints, such as "107.6k / 1m (11%)". """
SHARES: re.Pattern[str] = re.compile(r"^\| (?P<name>[^|]+?) \| (?P<tokens>\d\S*) \| (?P<share>\S+) \|$", re.MULTILINE)
""" A row of the table of what fills the context, such as "| Messages | 290.6k | 29.1% |". """
SHARES_TITLE: str = "### Estimated usage by category"
MAGNITUDES: dict[str, int] = {"k": 1000, "m": 1_000_000}
""" What the suffix of a number of tokens multiplies it by. """


# Classes
class Limit(msgspec.Struct, frozen=True):
	percent: float = msgspec.field(name="utilization")
	resets_at: datetime | None = None
	""" None for a window nothing was used in. """


class PlanUsage(msgspec.Struct, frozen=True):
	window: Limit = msgspec.field(name="five_hour")
	""" The 5-hour window. """
	week: Limit = msgspec.field(name="seven_day")


class Usage(msgspec.Struct, frozen=True):
	rate_limits: PlanUsage | None = None


class Answer(msgspec.Struct, frozen=True):
	response: Usage | None = None
	""" None when Claude Code refused the request. """


class Line(msgspec.Struct, frozen=True):
	""" A line of the session, of which only the answer to a request has a `response`. """
	response: Answer | None = None


@dataclass(frozen=True)
class Share:
	name: str
	tokens: str
	""" As `/context` writes it, such as "2.4k". """
	percent: str
	""" As `/context` writes it, such as "29.1%". """


@dataclass(frozen=True)
class ContextUsage:
	model: str
	tokens: str
	""" The size of the conversation as `/context` writes it, such as "107.6k / 1m (11%)". """
	shares: tuple[Share, ...]
	""" What fills the context, from the largest to the smallest, the free space last. """


# Functions
def limit_reset(message: str, now: datetime) -> int:
	""" When the plan's limit that ended a turn resets, in Unix seconds, from the turn's error message, 0 for another error.
	Claude Code writes a local time without the year, and sometimes without the date.

	>>> now = datetime(2026, 12, 31, 22)
	>>> dates = "8:45pm (Europe/Paris)", "11pm (Europe/Paris)", "Jan 1, 12:30am (Europe/Paris)"
	>>> [f"{datetime.fromtimestamp(limit_reset(f'Your limit · resets {date}', now)):%Y-%m-%d %H:%M}" for date in dates]
	['2027-01-01 20:45', '2026-12-31 23:00', '2027-01-01 00:30']
	>>> limit_reset("API Error: Rate limit reached", now), limit_reset("You've hit your monthly spend limit", now)
	(0, 0)
	"""
	clock = message.partition("limit · resets ")[2].split(" (")[0]
	if ":" not in clock:
		clock = re.sub(r"(am|pm)$", r":00\1", clock)

	try:
		if "," in clock:
			reset = datetime.strptime(f"{now.year} {clock}", "%Y %b %d, %I:%M%p")
			if reset < now:
				reset = reset.replace(year=now.year + 1)
		else:
			reset = datetime.combine(now.date(), datetime.strptime(clock, "%I:%M%p").time())
			if reset < now:
				reset += timedelta(days=1)
	except ValueError:
		return 0
	return int(reset.timestamp())


def read_plan_usage(output: str) -> PlanUsage | None:
	""" The limits among the lines a session answers `ASK_LIMITS` with, None for an account that has none.

	>>> limits = {"five_hour": {"utilization": 65, "resets_at": "2026-12-24T02:00:00+00:00"}, "seven_day": {"utilization": 0}}
	>>> answer = {"type": "control_response", "response": {"subtype": "success", "response": {"rate_limits": limits}}}
	>>> usage = read_plan_usage('{"type": "system"}\\n' + json.dumps(answer))
	>>> usage.window.percent, usage.window.resets_at.hour, usage.week
	(65.0, 2, Limit(percent=0.0, resets_at=None))
	>>> read_plan_usage('{"type": "control_response", "response": {"subtype": "error", "error": "unknown request"}}') is None
	True
	"""
	lines = [msgspec.json.decode(line, type=Line) for line in output.splitlines()]
	usage = next((line.response.response for line in lines if line.response), None)
	return usage.rate_limits if usage else None


def read_context(panel_text: str) -> ContextUsage | None:
	""" The model, size and shares of a `/context` panel, None when it does not show them the way it did. """
	if not (match := CONTEXT.search(panel_text)):
		return None
	table = panel_text.split(SHARES_TITLE)[-1].split("###")[0]
	shares = sorted(
		(Share(row["name"], row["tokens"], row["share"]) for row in SHARES.finditer(table) if "deferred" not in row["name"]),
		key=lambda share: (share.name == "Free space", -tokens(share.tokens)),
	)
	return ContextUsage(match["model"], match["tokens"], tuple(shares)) if shares else None


def tokens(amount: str) -> float:
	""" A number of tokens as `/context` writes it.

	>>> tokens("2.4k"), tokens("671"), tokens("1m")
	(2400.0, 671.0, 1000000.0)
	"""
	return float(amount.rstrip("km")) * MAGNITUDES.get(amount[-1], 1)


def plan_usage(creationflags: int = NO_WINDOW, *, env: dict[str, str] | None = None) -> PlanUsage | None:
	""" The limits of the account of `env`, asked of a session that loads no settings, so that it runs none of the user's hooks. """
	arguments = (
		"--print", "--input-format", "stream-json", "--output-format", "stream-json", "--verbose", "--no-session-persistence",
		"--setting-sources", "",
	)
	return read_plan_usage(run(*arguments, given=ASK_LIMITS, cwd=HOME, timeout=PANEL_S, creationflags=creationflags, env=env).stdout)


def context(session_id: str, creationflags: int = NO_WINDOW, *, env: dict[str, str] | None = None) -> ContextUsage | None:
	""" The `/context` of a conversation. """
	arguments = ("-p", "/context", "--no-session-persistence", "--resume", session_id, "--fork-session", "--allow-account-switch")
	return read_context(run(*arguments, cwd=HOME, timeout=PANEL_S, creationflags=creationflags, env=env).stdout)

