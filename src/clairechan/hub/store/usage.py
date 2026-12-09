""" What the turns and the background agents used. """
# Imports
import time

from stouputils.typing import JsonDict

from clairechan.hub.store.database import Database
from clairechan.hub_protocol import to_hub

# Constants
USAGE: tuple[str, ...] = ("input", "output", "cache_read", "cache_write", "cost", "duration_ms", "steps", "context")
""" The numbers a turn's usage carries, as the runners tell them. """
TOTALS: str = (
	"COUNT(*), SUM(input), SUM(output), SUM(cache_read), SUM(cache_write), SUM(cost), SUM(duration_ms), SUM(steps), MAX(context)"
)
TOTAL_NAMES: tuple[str, ...] = (
	"turns", "input", "output", "cache_read", "cache_write", "cost", "duration_ms", "steps", "peak_context",
)
AGENT_COLUMNS: tuple[str, ...] = (
	"agent", "session", "description", "model", "turns", "peak_context", "input", "output", "cache_read", "cache_write", "at",
)
""" What the PC tells of a background agent, its last line of the usage log. """
AGENT_TOTALS: str = "COUNT(*), SUM(turns), MAX(peak_context), SUM(input), SUM(output), SUM(cache_read), SUM(cache_write)"
AGENT_NAMES: tuple[str, ...] = ("agents", "turns", "peak_context", "input", "output", "cache_read", "cache_write")


# Classes
class Usage(Database):
	def add_usage(self, conversation_id: str, runner: str, spent: to_hub.Usage) -> None:
		""" Keeps what a turn used, as `hub_protocol.events.usage_of` tells it. """
		row = (conversation_id, runner, spent.account, spent.model, *(getattr(spent, name) for name in USAGE), time.time())
		columns = f"conversation, runner, account, model, {', '.join(USAGE)}, at"
		with self.db:
			self.db.execute(f"INSERT INTO usage ({columns}) VALUES ({', '.join('?' * len(row))})", row)

	def usage(self, since: float) -> JsonDict:
		""" What the turns since `since` used: in all, by day, by conversation with its last context, and by model and account,
		and what the background agents used. """
		days = self.db.execute(
			f"SELECT date(at, 'unixepoch', 'localtime') AS day, {TOTALS} FROM usage WHERE at >= ? GROUP BY day ORDER BY day",
			(since,),
		).fetchall()
		conversations = self.db.execute(
			f"SELECT usage.conversation, COALESCE(conversations.title, ''), {TOTALS}, "
			"(SELECT context FROM usage AS last WHERE last.conversation = usage.conversation ORDER BY last.id DESC LIMIT 1) "
			"FROM usage LEFT JOIN conversations ON conversations.id = usage.conversation WHERE usage.at >= ? "
			"GROUP BY usage.conversation ORDER BY SUM(usage.cache_read) + SUM(usage.cache_write) + SUM(usage.input) DESC",
			(since,),
		).fetchall()
		models = self.db.execute(
			f"SELECT model, account, runner, {TOTALS} FROM usage WHERE at >= ? "
			"GROUP BY model, account, runner ORDER BY SUM(cost) DESC",
			(since,),
		).fetchall()
		return {
			"total": counted(TOTAL_NAMES, self.db.execute(f"SELECT {TOTALS} FROM usage WHERE at >= ?", (since,)).fetchone()),
			"days": [{"day": row[0], **counted(TOTAL_NAMES, row[1:])} for row in days],
			"conversations": [
				{"id": row[0], "title": row[1], **counted(TOTAL_NAMES, row[2:-1]), "context": row[-1] or 0} for row in conversations
			],
			"models": [
				{"model": row[0], "account": row[1], "runner": row[2], **counted(TOTAL_NAMES, row[3:])} for row in models
			],
			"agents": self.agent_usage(since),
		}

	def set_agents(self, agents: list[to_hub.Agent]) -> None:
		""" Keeps what each background agent used, as the PC's log tells it: an agent told again takes its latest totals. """
		rows = [tuple(getattr(agent, name) for name in AGENT_COLUMNS) for agent in agents]
		with self.db:
			self.db.executemany(
				f"INSERT OR REPLACE INTO agents ({', '.join(AGENT_COLUMNS)}) VALUES ({', '.join('?' * len(AGENT_COLUMNS))})", rows,
			)

	def agent_usage(self, since: float) -> JsonDict:
		""" What the background agents that stopped since `since` used: in all, by day, by model, by conversation or child session. """
		order = "ORDER BY SUM(agents.cache_read) + SUM(agents.cache_write) + SUM(agents.input) DESC"
		days = self.db.execute(
			f"SELECT date(at, 'unixepoch', 'localtime') AS day, {AGENT_TOTALS} FROM agents WHERE at >= ? GROUP BY day ORDER BY day",
			(since,),
		).fetchall()
		models = self.db.execute(
			f"SELECT model, {AGENT_TOTALS} FROM agents WHERE at >= ? GROUP BY model {order}", (since,),
		).fetchall()
		sessions = self.db.execute(
			"SELECT agents.session, COALESCE(MAX(conversations.id), ''), COALESCE(MAX(conversations.title), "
			"(SELECT description FROM agents AS child WHERE child.agent = agents.session), ''), "
			f"{AGENT_TOTALS} FROM agents LEFT JOIN conversations ON conversations.session = agents.session "
			f"WHERE agents.at >= ? GROUP BY agents.session {order}",
			(since,),
		).fetchall()
		return {
			"total": counted(AGENT_NAMES, self.db.execute(f"SELECT {AGENT_TOTALS} FROM agents WHERE at >= ?", (since,)).fetchone()),
			"days": [{"day": row[0], **counted(AGENT_NAMES, row[1:])} for row in days],
			"models": [{"model": row[0], **counted(AGENT_NAMES, row[1:])} for row in models],
			"conversations": [
				{"session": row[0], "id": row[1], "title": row[2], **counted(AGENT_NAMES, row[3:])} for row in sessions
			],
		}


# Functions
def counted(names: tuple[str, ...], row: tuple[object, ...]) -> JsonDict:
	""" The sums of a row of totals under their names, a sum over nothing being 0.

	>>> counted(("agents", "turns"), (2, None))
	{'agents': 2, 'turns': 0}
	"""
	return {name: value or 0 for name, value in zip(names, row, strict=True)}

