""" What the turns and the background agents used. """
# Imports
import sqlite3
import time

import msgspec
from stouputils.typing import JsonDict

from clairechan.hub.store.database import Database
from clairechan.hub_protocol import to_hub

# Constants
USAGE: tuple[str, ...] = ("input", "output", "cache_read", "cache_write", "cost", "duration_ms", "steps", "context")
""" The numbers a turn's usage carries, as the runners tell them. """
TOTALS: str = (
	"COUNT(*) AS turns, SUM(usage.input) AS input, SUM(usage.output) AS output, SUM(usage.cache_read) AS cache_read, "
	"SUM(usage.cache_write) AS cache_write, SUM(usage.cost) AS cost, SUM(usage.duration_ms) AS duration_ms, "
	"SUM(usage.steps) AS steps, MAX(usage.context) AS peak_context"
)
""" The sums of the turns of a group, under the names of `TOTAL_NAMES`. A column is qualified, so that its alias never replaces it. """
TOTAL_NAMES: tuple[str, ...] = (
	"turns", "input", "output", "cache_read", "cache_write", "cost", "duration_ms", "steps", "peak_context",
)
TURN_INSERT: str = (
	f"INSERT INTO usage (conversation, runner, account, model, {', '.join(USAGE)}, at) "
	f"VALUES (:conversation, :runner, :account, :model, {', '.join(f':{name}' for name in USAGE)}, :at)"
)
""" Keeps a turn's usage, as the fields of its event and its `conversation`, `runner` and `at`. """
AGENT_FIELDS: tuple[str, ...] = tuple(field.name for field in msgspec.structs.fields(to_hub.Agent))
AGENT_INSERT: str = (
	f"INSERT OR REPLACE INTO agents ({', '.join(AGENT_FIELDS)}) VALUES ({', '.join(f':{name}' for name in AGENT_FIELDS)})"
)
""" Keeps what the PC tells of a background agent, its last line of the usage log, from the fields of `to_hub.Agent`. """
AGENT_TOTALS: str = (
	"COUNT(DISTINCT substr(agents.agent, 1, instr(agents.agent || ':', ':') - 1)) AS agents, "
	"SUM(agents.turns) AS turns, MAX(agents.peak_context) AS peak_context, SUM(agents.input) AS input, "
	"SUM(agents.output) AS output, SUM(agents.cache_read) AS cache_read, SUM(agents.cache_write) AS cache_write"
)
AGENT_NAMES: tuple[str, ...] = ("agents", "turns", "peak_context", "input", "output", "cache_read", "cache_write")


# Classes
class Usage(Database):
	def add_usage(self, conversation_id: str, runner: str, spent: to_hub.Usage) -> None:
		""" Keeps what a turn used, as `hub_protocol.events.usage_of` tells it. """
		turn = {**msgspec.structs.asdict(spent), "conversation": conversation_id, "runner": runner, "at": time.time()}
		with self.db:
			self.db.execute(TURN_INSERT, turn)

	def usage(self, since: float) -> JsonDict:
		""" What the turns since `since` used: in all, by day, by conversation with its last context, and by model and account,
		and what the background agents used. """
		days = self.db.execute(
			f"SELECT date(usage.at, 'unixepoch', 'localtime') AS day, {TOTALS} FROM usage WHERE usage.at >= ? "
			"GROUP BY day ORDER BY day",
			(since,),
		).fetchall()
		conversations = self.db.execute(
			"SELECT usage.conversation AS id, COALESCE(conversations.title, '') AS title, "
			f"{TOTALS}, "
			"(SELECT last.context FROM usage AS last WHERE last.conversation = usage.conversation ORDER BY last.id DESC LIMIT 1) "
			"AS context "
			"FROM usage LEFT JOIN conversations ON conversations.id = usage.conversation WHERE usage.at >= ? "
			"GROUP BY usage.conversation ORDER BY SUM(usage.cache_read) + SUM(usage.cache_write) + SUM(usage.input) DESC",
			(since,),
		).fetchall()
		models = self.db.execute(
			f"SELECT usage.model AS model, usage.account AS account, usage.runner AS runner, {TOTALS} FROM usage WHERE usage.at >= ? "
			"GROUP BY usage.model, usage.account, usage.runner ORDER BY SUM(usage.cost) DESC",
			(since,),
		).fetchall()
		total = self.db.execute(f"SELECT {TOTALS} FROM usage WHERE usage.at >= ?", (since,)).fetchone()
		return {
			"total": counted(TOTAL_NAMES, total),
			"days": [{"day": row["day"], **counted(TOTAL_NAMES, row)} for row in days],
			"conversations": [
				{"id": row["id"], "title": row["title"], **counted(TOTAL_NAMES, row), "context": row["context"] or 0}
				for row in conversations
			],
			"models": [
				{"model": row["model"], "account": row["account"], "runner": row["runner"], **counted(TOTAL_NAMES, row)}
				for row in models
			],
			"agents": self.agent_usage(since),
		}

	def set_agents(self, agents: list[to_hub.Agent]) -> None:
		""" Keeps what each background agent used, as the PC's log tells it: an agent told again takes its latest totals. """
		with self.db:
			self.db.executemany(AGENT_INSERT, [msgspec.structs.asdict(agent) for agent in agents])

	def agent_usage(self, since: float) -> JsonDict:
		""" What the background agents that stopped since `since` used: in all, by day, by model, by conversation or child session. """
		order = "ORDER BY SUM(agents.cache_read) + SUM(agents.cache_write) + SUM(agents.input) DESC"
		days = self.db.execute(
			f"SELECT date(agents.at, 'unixepoch', 'localtime') AS day, {AGENT_TOTALS} FROM agents WHERE agents.at >= ? "
			"GROUP BY day ORDER BY day",
			(since,),
		).fetchall()
		models = self.db.execute(
			f"SELECT agents.model AS model, {AGENT_TOTALS} FROM agents WHERE agents.at >= ? GROUP BY agents.model {order}", (since,),
		).fetchall()
		sessions = self.db.execute(
			"SELECT agents.session AS session, COALESCE(MAX(conversations.id), '') AS id, COALESCE(MAX(conversations.title), "
			"(SELECT child.description FROM agents AS child WHERE child.agent = agents.session), '') AS title, "
			f"{AGENT_TOTALS} FROM agents LEFT JOIN conversations ON conversations.session = agents.session "
			f"WHERE agents.at >= ? GROUP BY agents.session {order}",
			(since,),
		).fetchall()
		total = self.db.execute(f"SELECT {AGENT_TOTALS} FROM agents WHERE agents.at >= ?", (since,)).fetchone()
		return {
			"total": counted(AGENT_NAMES, total),
			"days": [{"day": row["day"], **counted(AGENT_NAMES, row)} for row in days],
			"models": [{"model": row["model"], **counted(AGENT_NAMES, row)} for row in models],
			"conversations": [
				{"session": row["session"], "id": row["id"], "title": row["title"], **counted(AGENT_NAMES, row)} for row in sessions
			],
		}


# Functions
def counted(names: tuple[str, ...], row: sqlite3.Row) -> JsonDict:
	""" The sums of a row of totals under their names, a sum over nothing being 0.

	>>> db = sqlite3.connect(":memory:")
	>>> db.row_factory = sqlite3.Row
	>>> counted(("agents", "turns"), db.execute("SELECT 2 AS agents, NULL AS turns").fetchone())
	{'agents': 2, 'turns': 0}
	>>> db.close()
	"""
	return {name: row[name] or 0 for name in names}

