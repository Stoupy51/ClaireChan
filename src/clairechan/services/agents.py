""" What the session's tool calls and its background agents do, the agents read from the transcripts Claude Code keeps. """
# Imports
import json
import re
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import urlparse

from stouputils.typing import JsonDict

from clairechan.agents import conversations
from clairechan.claude_code import SESSION_ID, transcripts
from clairechan.config import APP_DATA
from clairechan.i18n import tr
from clairechan.report import Report, Slice
from clairechan.services import desktop

# Constants
RECENT_S: int = 6 * 3600
""" The agents that did nothing for longer than this are left out. """
ACTIVE_S: int = 180
""" An agent that did nothing for this long is not running any more, or stuck. """
MAX_AGENTS: int = 3
HANDBACK: str = "SubagentHandback"
""" The tool an agent ends with, to hand its report back. """
PERIOD_UNITS: dict[str, float] = {"mois": 30, "month": 30, "semaine": 7, "week": 7}
""" Days in each unit a period is spoken in, which `period_days` looks for in its text. """
USAGE_LOG: Path = APP_DATA / "usage.jsonl"
""" One line per time an agent stopped, holding what it used since it started: the last line of an agent is its total. """
KINDS: tuple[str, ...] = (*transcripts.CONTEXT_KINDS, "output_tokens")
""" The token counts of a line of `USAGE_LOG`. """


# Functions
def progress() -> str:
	""" Where the background agents of the session stand: what each is, how long it runs, how many tool calls it made and the last. """
	now = time.time()
	recent = sorted(
		(path for path in transcripts.agents_of(SESSION_ID.read_text()) if now - path.stat().st_mtime < RECENT_S),
		key=lambda path: path.stat().st_mtime, reverse=True,
	)[:MAX_AGENTS]
	if not recent:
		return tr("No agent worked on this session lately.", "Aucun agent n'a travaillé récemment sur cette session.")
	return "\n".join(describe_agent(path, now) for path in recent)


def describe_agent(transcript: Path, now: float) -> str:
	""" One line about an agent: its task, running or finished, its age, its tool calls and what it did last. """
	meta = transcripts.read_meta(transcript)
	rows = transcripts.read_rows(transcript)
	answers = [row["message"] for row in rows if row["type"] == "assistant"]
	if not answers:
		return tr(f"{meta['description']}: starting.", f"{meta['description']} : démarrage.")
	calls = [block for answer in answers for block in answer["content"] if block["type"] == "tool_use"]
	finished = answers[-1].get("stop_reason") == "end_turn" or (bool(calls) and calls[-1]["name"] == HANDBACK)
	idle_s = now - transcript.stat().st_mtime
	started = datetime.fromisoformat(next(row["timestamp"] for row in rows if "timestamp" in row))
	age_min = round((now - started.timestamp()) / 60)
	silent = tr("silent for ", "silencieux depuis ") + f"{round(idle_s / 60)} min"
	state = tr("finished", "terminé") if finished else tr("running", "en cours") if idle_s < ACTIVE_S else silent
	last = describe_tool(calls[-1]["name"], calls[-1]["input"]) if calls else "-"
	return tr(
		f"{meta['description']}: {state}, {age_min} min, {len(calls)} tool calls, last: {last}.",
		f"{meta['description']} : {state}, {age_min} min, {len(calls)} appels d'outils, dernier : {last}.",
	)


def log_usage(session_transcript: str, agent_id: str) -> None:
	""" Appends to `USAGE_LOG` what an agent of a session used so far, skipping Claude Code's helpers, which keep no transcript. """
	transcript = transcripts.agent_of(Path(session_transcript), agent_id)
	if not transcript.exists():
		return
	log_transcript(transcript, agent_id, transcripts.read_meta(transcript)["description"], Path(session_transcript).stem)


def log_child_usage(session_id: str, name: str) -> None:
	""" Appends to `USAGE_LOG` what a child session used so far, then what each of its own agents did. """
	for transcript in transcripts.sessions(session_id):
		log_transcript(transcript, session_id, name, session_id)
		for agent_id in transcripts.agent_ids(transcript):
			log_usage(str(transcript), agent_id)


def log_transcript(transcript: Path, agent: str, description: str, session: str) -> None:
	""" Appends to `USAGE_LOG` the tokens, turns and largest context of a transcript, under the model of its last reply
	and the session it ran for: the conversation's own, or the child session's. """
	replies = transcripts.replies(transcripts.read_rows(transcript))
	usages = [reply["usage"] for reply in replies]
	line = {
		"time": datetime.now().isoformat(timespec="seconds"), "agent": agent, "description": description, "session": session,
		"model": replies[-1]["model"] if replies else "", "turns": len(usages),
		"peak_context": max(map(transcripts.context_size, usages), default=0),
		**{kind: sum(usage.get(kind, 0) for usage in usages) for kind in KINDS},
	}
	with USAGE_LOG.open("a", encoding="utf-8") as log:
		log.write(json.dumps(line) + "\n")


def period_days(period: str) -> float:
	""" The days a spoken period covers, one day when it names none.

	>>> period_days("le dernier mois"), period_days("les 7 derniers jours"), period_days("2 semaines"), period_days("0,5")
	(30.0, 7.0, 14.0, 0.5)
	>>> period_days("")
	1.0
	"""
	count = re.search(r"\d+(?:[.,]\d+)?", period)
	days = next((days for unit, days in PERIOD_UNITS.items() if unit in period.lower()), 1)
	return float(count.group().replace(",", ".")) * days if count else float(days)


def usage(days: float = 1, *, by_conversation: bool = False) -> Report:
	""" What the agents used over the last `days`, one slice per model, or per conversation, sized by the tokens it wrote. """
	since = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
	period = tr("last day", "dernier jour") if days == 1 else tr(f"last {days:g} days", f"{days:g} derniers jours")
	totals: dict[str, JsonDict] = {}
	for line in USAGE_LOG.read_text(encoding="utf-8").splitlines() if USAGE_LOG.exists() else []:
		row: JsonDict = json.loads(line)
		if row["time"] >= since:
			totals[row["agent"]] = row

	if not totals:
		return Report(tr(f"No agent used anything in the {period}.", f"Aucun agent n'a rien consommé sur : {period}."), ())

	everything = list(totals.values())
	groups: defaultdict[str, list[JsonDict]] = defaultdict(list)
	for row in everything:
		groups[row.get("session", "") if by_conversation else row["model"]].append(row)
	labels = session_names(everything) if by_conversation else {}
	written = sum(row["output_tokens"] for row in everything)
	slices = tuple(
		Slice(
			key=key, label=labels.get(key, key), amount=activity(rows), share=token_counts(rows),
			fraction=sum(row["output_tokens"] for row in rows) / max(written, 1),
		)
		for key, rows in groups.items()
	)
	title = tr("Agents by conversation", "Agents par conversation") if by_conversation else "Agents"
	return Report(f"{title}, {period}\n{activity(everything)}\n{token_counts(everything)}", slices)


def session_names(rows: list[JsonDict]) -> dict[str, str]:
	""" What the sessions of lines of `USAGE_LOG` are called: the conversation's name, a child session's own,
	or the start of its id, and for the lines from before the log held sessions, a name of their own. """
	children = {row["agent"]: row["description"] for row in rows if row["agent"] == row.get("session")}
	known = conversations.names_by_session() | children
	earlier = tr("Before conversations were logged", "Avant le suivi par conversation")
	sessions = {row.get("session", "") for row in rows}
	return {session: known.get(session, session[:8]) if session else earlier for session in sessions}


def activity(rows: list[JsonDict]) -> str:
	""" How many agents lines of `USAGE_LOG` stand for, their turns and the largest context one of them reached. """
	turns = sum(row["turns"] for row in rows)
	peak = short_count(max(row["peak_context"] for row in rows))
	return tr(
		f"{len(rows)} agents, {turns} turns, largest context {peak}",
		f"{len(rows)} agents, {turns} tours, plus grand contexte {peak}",
	)


def token_counts(rows: list[JsonDict]) -> str:
	""" The tokens of lines of `USAGE_LOG`, by kind: what each turn reads, from the cache or not, and what the model writes. """
	new, cached, stored, written = (short_count(sum(row[kind] for row in rows)) for kind in KINDS)
	return tr(
		f"{cached} read from cache, {stored} written to cache, {new} uncached, {written} output",
		f"{cached} relus du cache, {stored} mis en cache, {new} hors cache, {written} écrits",
	)


def short_count(count: int) -> str:
	""" A token count in a few characters.

	>>> short_count(950), short_count(22_862), short_count(3_665_771), short_count(959_854_863)
	('950', '23k', '3.7M', '960M')
	"""
	if count >= 10_000_000:
		return f"{count / 1_000_000:.0f}M"
	if count >= 1_000_000:
		return f"{count / 1_000_000:.1f}M"
	return f"{count / 1000:.0f}k" if count >= 1000 else str(count)


def describe_tool(name: str, tool_input: JsonDict) -> str:
	""" What a tool call does, in a few words for the bubble.

	>>> describe_tool("Edit", {"file_path": "D:/repo/clairechan/app.py", "old_string": "a", "new_string": "b"})
	'edits app.py'
	>>> describe_tool("Bash", {"command": "git status", "description": "Show working tree status"})
	'Show working tree status'
	>>> describe_tool("mcp__clairechan__screenshot", {"screen": 2})
	'screenshot'
	"""
	match name:
		case "Read":
			return tr("reads ", "lit ") + Path(tool_input["file_path"]).name
		case "Write":
			return tr("writes ", "écrit ") + Path(tool_input["file_path"]).name
		case "Edit" | "MultiEdit":
			return tr("edits ", "modifie ") + Path(tool_input["file_path"]).name
		case "Bash" | "PowerShell":
			return tool_input.get("description") or tr("runs ", "lance ") + tool_input["command"][:60]
		case "Grep" | "Glob":
			return tr("searches ", "cherche ") + tool_input["pattern"]
		case "WebSearch":
			return tr(f'searches the web for "{tool_input["query"]}"', f"cherche « {tool_input['query']} » sur le web")
		case "WebFetch":
			return tr("reads ", "lit ") + urlparse(str(tool_input["url"])).netloc
		case "Agent" | "Task":
			return tr("hands off a task: ", "confie une tâche : ") + tool_input["description"]
		case "AskUserQuestion":
			return tool_input["questions"][0]["question"]
		case "mcp__clairechan__press" | "mcp__clairechan__fill" if element := desktop.ELEMENTS.get(str(tool_input["element"])):
			verb = tr("presses ", "appuie sur ") if name.endswith("press") else tr("fills ", "remplit ")
			return f"{verb}{element.label} ({Path(element.app).stem})"
		case _:
			return name.rsplit("__", 1)[-1]

