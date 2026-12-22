""" The `/usage` and `/context` panels, which a fresh `claude -p` prints in about 3 s without a model call. """
# Imports
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from clairechan.claude_code import HOME, NO_WINDOW, run

# Constants
PANEL_S: int = 90
""" How long `claude` has to print a panel: the low priority of the probes starves it while a game keeps the processor busy. """
PLAN_USAGE: re.Pattern[str] = re.compile(
	r"Current session: (?P<window>\d+)% used(?:[^\n]*?resets (?P<window_reset>[^\n]*))?[^\n]*\n"
	r"Current week \(all models\): (?P<week>\d+)% used(?:[^\n]*?resets (?P<week_reset>[^\n]*))?",
)
""" The two limits `/usage` prints, with optional reset dates, such as "Oct 19, 12am (Europe/Paris)".
What Claude Code writes between a share and its reset, such as "day 2 of 7", is skipped. """
CONTEXT: re.Pattern[str] = re.compile(r"\*\*Model:\*\* (?P<model>\S+)\s+\*\*Tokens:\*\* (?P<tokens>[^\n]*?)\s*\n")
""" The model and the size of the conversation `/context` prints, such as "107.6k / 1m (11%)". """
SHARES: re.Pattern[str] = re.compile(r"^\| (?P<name>[^|]+?) \| (?P<tokens>\d\S*) \| (?P<share>\S+) \|$", re.MULTILINE)
""" A row of the table of what fills the context, such as "| Messages | 290.6k | 29.1% |". """
SHARES_TITLE: str = "### Estimated usage by category"
MAGNITUDES: dict[str, int] = {"k": 1000, "m": 1_000_000}
""" What the suffix of a number of tokens multiplies it by. """


# Classes
@dataclass(frozen=True)
class Limit:
	percent: int
	resets: str
	""" When it resets, with its time zone, such as "Oct 19, 12am (Europe/Paris)". """

	def reset_at(self, now: datetime) -> int | None:
		""" Claude prints local times without the year, and sometimes without the date.

		>>> now = datetime(2026, 12, 31, 23)
		>>> Limit(90, "12:30am (Europe/Paris)").reset_at(now) == Limit(90, "Jan 1, 12:30am").reset_at(now)
		True
		"""
		clock = self.resets.split(" (")[0]
		if not clock:
			return None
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
			return None
		return int(reset.timestamp())


@dataclass(frozen=True)
class PlanUsage:
	window: Limit
	""" The 5-hour window. """
	week: Limit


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

	>>> now = datetime(2026, 12, 22, 14)
	>>> at = limit_reset("You've hit your 5-hour limit · resets 8:45pm (Europe/Paris)", now)
	>>> datetime.fromtimestamp(at).strftime("%H:%M")
	'20:45'
	>>> limit_reset("API Error: Rate limit reached", now), limit_reset("You've hit your monthly spend limit", now)
	(0, 0)
	"""
	return Limit(100, message.partition("limit · resets ")[2]).reset_at(now) or 0


def read_plan_usage(panel_text: str) -> PlanUsage | None:
	""" The limits of a `/usage` panel. Idle windows have no reset date.

	>>> read_plan_usage("Current session: 22% used · 1h of 5h · resets Oct 14\\nCurrent week (all models): 27% used, resets Oct 19")
	PlanUsage(window=Limit(percent=22, resets='Oct 14'), week=Limit(percent=27, resets='Oct 19'))
	>>> read_plan_usage("Current session: 0% used\\nCurrent week (all models): 100% used, resets Dec 13")
	PlanUsage(window=Limit(percent=0, resets=''), week=Limit(percent=100, resets='Dec 13'))
	>>> read_plan_usage("Usage is now shown on the web") is None
	True
	"""
	if not (match := PLAN_USAGE.search(panel_text)):
		return None
	return PlanUsage(Limit(int(match["window"]), match["window_reset"] or ""), Limit(int(match["week"]), match["week_reset"] or ""))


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
	return read_plan_usage(panel("/usage", creationflags=creationflags, env=env))


def context(session_id: str, creationflags: int = NO_WINDOW, *, env: dict[str, str] | None = None) -> ContextUsage | None:
	""" The `/context` of a conversation. """
	return read_context(panel("/context", "--resume", session_id, "--fork-session", creationflags=creationflags, env=env))


def panel(command: str, *options: str, creationflags: int = NO_WINDOW, env: dict[str, str] | None = None) -> str:
	""" What `claude` prints for the slash command. """
	arguments = ("-p", command, "--no-session-persistence", *options)
	return run(*arguments, cwd=HOME, timeout=PANEL_S, creationflags=creationflags, env=env).stdout

