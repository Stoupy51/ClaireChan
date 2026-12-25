""" What the end of a sister session tells: its report read for the user, and the line she keeps for her next turn. """
# Imports
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from clairechan.claude_code import transcripts
from clairechan.conversations import accounts
from clairechan.i18n import tr

# Constants
REPORT_PATH: re.Pattern[str] = re.compile(r"""(?:[A-Za-z]:[\\/]|/)[^\s"'`]*rapport\.md""")
STATUS_MARK: re.Pattern[str] = re.compile(r"^[🟢🟡🔴⚪]\s*")
ASKED_CHARS: int = 200


# Classes
@dataclass(frozen=True)
class Ending:
	""" A sister session that ended, with what its report tells the user. """
	name: str
	id: str
	asked: str
	""" The last thing anyone typed into it. """
	status: str
	""" The report's first line, or the last reply's when it wrote no report. """
	to_do: tuple[str, ...]
	""" The items of the report's `À toi`. """
	decisions: tuple[str, ...]
	""" The questions of the report's `Décisions`. """
	failed: bool
	quiet: bool
	""" Whether the user wrote to it themselves, so that it needs no announcing. """
	wake: bool
	""" Whether she asked to be woken for its end. """
	dream: bool = False
	""" Whether it is the dream of the shared memory. """

	@property
	def shown(self) -> str:
		""" The bubble: the status, each item the user must act on, and the decisions that wait. """
		lines = [self.status, *(f"- {item}" for item in self.to_do)]
		if self.decisions:
			lines.append(tr("Decisions: ", "Décisions : ") + " / ".join(self.decisions))
		return f"{self.name}\n" + "\n".join(lines)

	@property
	def spoken(self) -> str:
		return STATUS_MARK.sub("", self.status)

	@property
	def note(self) -> str:
		""" What she is told at her next turn, a line. """
		if self.quiet:
			return tr(
				f'The user asked sister session {self.name} ({self.id}): "{self.asked}". It ended: {self.status}',
				f"L'utilisateur a demandé à la session sœur {self.name} ({self.id}) : « {self.asked} ». Elle a fini : {self.status}",
			)
		return tr(
			f"Sister session {self.name} ({self.id}) ended: {self.status}",
			f"La session sœur {self.name} ({self.id}) a fini : {self.status}",
		)

	@property
	def wake_prompt(self) -> str:
		""" What wakes her: the report is already read, and the user already told. """
		return tr(
			f"The sister session {self.name} ({self.id}) has finished and the user was told: {self.shown}",
			f"La session sœur {self.name} ({self.id}) a fini et l'utilisateur est prévenu : {self.shown}",
		)


# Functions
def read(name: str, child_id: str, session: str, *, failed: bool, quiet: bool, wake: bool, dream: bool = False) -> Ending:
	""" Reads the child's transcript and the report its brief names, if it wrote one. """
	paths = accounts.Pool.load(accounts.FILE).transcripts(session) if session else []
	turns = transcripts.exchanges(row for path in paths for row in transcripts.read_rows(path))
	prompts = [text for kind, text in turns if kind == "prompt"]
	reply = next((text for kind, text in reversed(turns) if kind == "reply"), "")

	# The dream writes the same file every time, so one older than the session tells of an earlier one
	named = [Path(path) for path in REPORT_PATH.findall(prompts[0])] if prompts else []
	report = next((path for path in named if path.is_file() and began_before(paths, path.stat().st_mtime)), None)
	status, to_do, decisions = summary(report.read_text(encoding="utf-8")) if report else (reply.partition("\n")[0], (), ())

	return Ending(
		name=name, id=child_id, asked=(prompts[-1] if prompts else "")[:ASKED_CHARS], status=status or tr("Ended.", "Terminé."),
		to_do=to_do, decisions=decisions, failed=failed, quiet=quiet, wake=wake, dream=dream,
	)


def began_before(paths: list[Path], moment: float) -> bool:
	""" Whether a session, read from its transcripts, had an entry by then, in Unix seconds: its first ones settle it. """
	stamps = (row["timestamp"] for path in paths for row in transcripts.read_rows(path) if "timestamp" in row)
	return any(datetime.fromisoformat(stamp).timestamp() <= moment for stamp in stamps)


def summary(report: str) -> tuple[str, tuple[str, ...], tuple[str, ...]]:
	""" The status line, the items of `À toi` and the questions of `Décisions` of a report in the format of `REPORTS`.

	>>> report = "# Sujet\\n\\n🟢 Ça marche.\\n\\n## À toi\\n\\n- 🔴 **Patch** : à appliquer.\\n\\n## Décisions\\n\\n1. **Garder ?**"
	>>> summary(report)
	('🟢 Ça marche.', ('🔴 Patch : à appliquer.',), ('Garder ?',))
	"""
	lines = report.splitlines()
	status = next((line for line in lines if line.strip() and not line.startswith("#")), "")
	section = ""
	to_do: list[str] = []
	decisions: list[str] = []
	for line in lines:
		if line.startswith("## "):
			section = line[3:].strip()
		elif section == "À toi" and line.startswith("- "):
			to_do.append(line[2:].replace("**", ""))
		elif section == "Décisions" and re.match(r"\d+\. ", line):
			decisions.append(line.partition(" ")[2].replace("**", ""))
	return status, tuple(to_do), tuple(decisions)

