""" What the dream measures per model and per kind of project, to tell which model a kind of task is best given. """
# Imports
from collections import defaultdict
from pathlib import Path

from clairechan.face.actions.dream.measures import ASSISTANT, MEASURES, Figures, Session, Span, amount, scope, summed
from clairechan.face.actions.dream.memory import project_tags
from clairechan.i18n import tr

# Constants
KINDS: tuple[str, ...] = ("minecraft-mod", "datapack", "web", "python")
""" The kinds of project a task is measured under, from the first tag its folder's files give (`project_memory.py`). """
MIN_TASKS: int = 10
""" Tasks a model and a kind need before their figures are worth reading. """


# Functions
def by_kind(sessions: list[Session], assistant: str) -> list[Figures]:
	""" The figures of each model and kind of project, the assistant conversation left out. """
	parents = {session.id: session for session in sessions if not session.parent}
	cells: defaultdict[tuple[str, str, str], list[tuple[Span, bool]]] = defaultdict(list)
	for session in sessions:
		parent = parents.get(session.parent)
		kind = kind_of((parent or session).cwd)
		corrected = [span.correction for span in session.spans[1:]] + [False]
		for span, again in zip(session.spans, corrected, strict=True):
			if (name := scope(session, span, parent, assistant)) != ASSISTANT:
				cells[(session.engine, name, kind)].append((span, again))
	rows = [summed(engine, name, counted, kind=kind) for (engine, name, kind), counted in sorted(cells.items())]
	return [row for row in rows if row.replies or row.tasks]


def kind_of(cwd: str) -> str:
	""" The first of `KINDS` that the project of a folder has, `other` when it has none. """
	tags = project_tags(Path(cwd)) if cwd else set[str]()
	return next((kind for kind in KINDS if kind in tags), "other")


def by_kind_table(cells: list[Figures]) -> list[str]:
	""" Each model and kind of project with its tokens per task done and corrections per 100 tasks, or that it has too few tasks.

	>>> row = Figures(engine="Codex", scope="gpt", kind="python", tasks=4, done=3, corrections=1, replies=9, tool_calls=20, errors=2,
	...     shell_edits=1, read=900, input=10, write=0, output=20)
	>>> by_kind_table([row])[-1]
	'| Codex gpt | python | too few tasks (4) | too few tasks (4) |'
	"""
	if not cells:
		return []
	labels = [tr(row.english, row.french) for row in MEASURES[:2]]
	title = tr("**By model and kind of project**", "**Par modèle et type de projet**")
	lines = ["", title, f"| | | {labels[0]} | {labels[1]} |", "|---|---|---|---|"]
	for figures in cells:
		few = tr(f"too few tasks ({figures.tasks})", f"trop peu de tâches ({figures.tasks})")
		enough = [f"{amount(row.value(figures))} ({row.count(figures)})" for row in MEASURES[:2]]
		values = [few, few] if figures.tasks < MIN_TASKS else enough
		lines.append(f"| {figures.engine} {figures.scope} | {figures.kind} | {values[0]} | {values[1]} |")
	return lines

