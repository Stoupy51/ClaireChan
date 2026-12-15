""" What the sessions cost per task done and how often the user corrected them, over what one pass of the dream reads.

A task is a message the user typed, done unless the next one they type corrects it. The engines are measured apart.
"""
# Imports
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date

import msgspec

from clairechan.i18n import tr

# Constants
CLAUDE: str = "Claude Code"
CODEX: str = "Codex"
ASSISTANT: str = "assistant"
""" The scope of the conversation her voice talks to, measured apart from the models. """
EVERY_SESSION: str = "all"
INTERRUPTION: str = "[Request interrupted"
""" How Claude Code writes, as a message of the user, that they stopped a turn. """
MACHINE_TYPED: re.Pattern[str] = re.compile(
	r"/|<(?!pasted_content)|The sister session |La session sœur |I hit my usage limit while you were working",
)
""" The start of a message a session gets that the user did not type: a slash command, what Claude Code or her face writes. """
CORRECTION: re.Pattern[str] = re.compile(
	r"je te l'avais|je t'avais|t'avais dit|je t'ai (?:déjà |pourtant )?(?:dit|demandé)|j'avais (?:dit|demandé)"
	r"|je viens de (?:te )?(?:dire|stopper|arrêter)|tu (?:as|n'as) (?:oublié|pas fait|mal )|t'as (?:oublié|pas fait|mal )|toujours pas"
	r"|c'est (?:faux|pas ça|pas ce que)|pas ce que je|pourquoi (?:t'as|tu as)|n'a rien (?:r[ée]gl|chang|corrig)|mauvais sens"
	r"|(?:marche|fonctionne) (?:encore |plus )?pas|d'o[uù] tu te permet|^\s*(?:non|no)[.,!]|^\s*(?:probl[eè]me|comment ça)\b|\bwtf\b"
	r"|i told you|you forgot|(?:that's|it's) (?:wrong|not what)|still (?:not|doesn't)|why did you|(?:doesn't|didn't) (?:work|fix)",
	re.IGNORECASE,
)
""" What a message says when it corrects the task before, taken from the user's own corrections: one said otherwise is missed. """
SHELL_EDIT: re.Pattern[str] = re.compile(
	r"<<-?\s*['\"]?\w+['\"]?[ \t]*(?:>|\|\s*tee\b)|(?<![\d&])>>?\s*['\"]?[\w./\\:~$-]+['\"]?[ \t]+<<"
	r"|\bsed\s+(?:-\w+\s+)*-i|\bperl\s+-\w*i|\b(?:Set|Add)-Content\b|\bOut-File\b|WriteAll(?:Text|Lines|Bytes)"
	r"|\.write_(?:text|bytes)\(|\bopen\([^)\n]*,\s*['\"][wax]\+?b?['\"]",
)
""" A shell command that writes a file: a heredoc into it, `sed -i`, `Set-Content`, or a script that writes one. """


# Classes
@dataclass(frozen=True)
class Tokens:
	read: int = 0
	""" Read back from the cache. """
	input: int = 0
	""" Neither read from the cache nor written to it. """
	write: int = 0
	output: int = 0

	def __add__(self, other: Tokens) -> Tokens:
		return Tokens(self.read + other.read, self.input + other.input, self.write + other.write, self.output + other.output)

	def __sub__(self, other: Tokens) -> Tokens:
		return Tokens(self.read - other.read, self.input - other.input, self.write - other.write, self.output - other.output)


# Filled by its engine's reader, line by line
@dataclass
class Span:
	""" What a session did from a message the user typed up to the next one, or from where the pass starts reading. """
	start: str
	""" Its first line's ISO timestamp. """
	model: str = ""
	task: bool = False
	""" It opens on a message the user typed. """
	correction: bool = False
	""" That message corrects the task before, or follows a turn the user interrupted. """
	interrupted: bool = False
	replies: int = 0
	tool_calls: int = 0
	errors: int = 0
	shell_edits: int = 0
	tokens: Tokens = field(default_factory=Tokens)

	def call(self, command: str = "", *, failed: bool = False) -> None:
		""" Counts a tool call, a shell one with its script. """
		self.tool_calls += 1
		self.errors += failed
		self.shell_edits += bool(SHELL_EDIT.search(command))

	def reply(self, model: str, tokens: Tokens) -> None:
		self.replies += 1
		self.model = self.model or model
		self.tokens += tokens


@dataclass(frozen=True)
class Session:
	engine: str
	id: str
	parent: str
	""" The session that started it as an agent, whose task it works for, empty for one the user talks to. """
	spans: list[Span]
	cwd: str = ""
	""" The folder it worked in, whose files tell the kind of project. """


class Figures(msgspec.Struct, frozen=True, kw_only=True):
	""" The sum of the spans of one engine and one scope. """
	engine: str
	scope: str
	""" A model's id, `ASSISTANT`, or `EVERY_SESSION` for the whole engine. """
	kind: str = ""
	""" The kind of project, for the figures of `Pass.kinds`. """
	tasks: int
	done: int
	corrections: int
	replies: int
	tool_calls: int
	errors: int
	shell_edits: int
	read: int
	input: int
	write: int
	output: int

	@property
	def cost(self) -> float:
		""" The tokens weighted as the API prices them: a token written to the cache is 12.5 read back, an output one 50. """
		return self.read + 10 * self.input + 12.5 * self.write + 50 * self.output


class Pass(msgspec.Struct, frozen=True):
	day: str
	figures: list[Figures]
	kinds: list[Figures] = []
	""" The same figures of each model and kind of project. """


@dataclass(frozen=True)
class Measure:
	english: str
	french: str
	value: Callable[[Figures], float]
	count: Callable[[Figures], int]
	""" What the value is computed from, shown beside it. """


# Constants
MEASURES: list[Measure] = [
	Measure(
		english="Weighted tokens per task done", french="Tokens pondérés par tâche faite",
		value=lambda figures: figures.cost / max(figures.done, 1), count=lambda figures: figures.done,
	),
	Measure(
		english="Corrections per 100 tasks", french="Corrections pour 100 tâches",
		value=lambda figures: 100 * figures.corrections / max(figures.tasks, 1), count=lambda figures: figures.corrections,
	),
	Measure(
		english="Tool errors per 100 calls", french="Erreurs pour 100 appels d'outils",
		value=lambda figures: 100 * figures.errors / max(figures.tool_calls, 1), count=lambda figures: figures.errors,
	),
	Measure(
		english="Edits through the shell per 100 calls", french="Éditions par le shell pour 100 appels",
		value=lambda figures: 100 * figures.shell_edits / max(figures.tool_calls, 1), count=lambda figures: figures.shell_edits,
	),
]
""" The rows of a scope's table, each a ratio so that passes of different lengths compare. """


# Functions
def typed(spans: list[Span], text: str, at: str, model: str = "") -> None:
	""" Opens a span on a message the session got as typed, unless the user did not type it, which an interruption only marks.

	>>> spans = [Span("")]
	>>> for text in ("Lance les tests", "/compact", "[Request interrupted by user]", "Encore ?", "Je t'avais dit de push"):
	...     typed(spans, text, "T")
	>>> [(span.task, span.correction) for span in spans]
	[(False, False), (True, False), (True, True), (True, True)]
	>>> said = ("Non. Ça n'a pas besoin d'opus", "ce que tu as fait n'a rien régler", "D'OU TU TE PERMET", "Problème : trop court")
	>>> [bool(CORRECTION.search(text)) for text in (*said, "Non merci, c'est parfait", "Pas besoin de tester, ça marche")]
	[True, True, True, True, False, False]
	"""
	if text.startswith(INTERRUPTION):
		spans[-1].interrupted = True
	elif not MACHINE_TYPED.match(text):
		spans.append(Span(at, model, task=True, correction=spans[-1].interrupted or bool(CORRECTION.search(text))))


def measure(sessions: list[Session], assistant: str) -> Pass:
	""" The figures of each engine, of the assistant conversation and of each model, an agent's spans counting for its parent's task.

	Args:
		assistant: The session her voice talks to.
	"""
	parents = {session.id: session for session in sessions if not session.parent}
	counted: list[tuple[str, str, Span, bool]] = []
	for session in sessions:
		corrected = [span.correction for span in session.spans[1:]] + [False]
		parent = parents.get(session.parent)
		counted += [
			(session.engine, scope(session, span, parent, assistant), span, again)
			for span, again in zip(session.spans, corrected, strict=True)
		]

	figures: list[Figures] = []
	for engine in (CLAUDE, CODEX):
		spans = [(name, span, again) for of, name, span, again in counted if of == engine]
		figures.append(summed(engine, EVERY_SESSION, [(span, again) for _, span, again in spans]))
		figures += [
			summed(engine, name, [(span, again) for named, span, again in spans if named == name])
			for name in {name for name, _, _ in spans}
		]
	ranked = sorted(figures, key=lambda row: (row.engine, row.scope != EVERY_SESSION, row.scope != ASSISTANT, -row.cost))
	return Pass(date.today().isoformat(), [row for row in ranked if row.replies or row.tasks])


def scope(session: Session, span: Span, parent: Session | None, assistant: str) -> str:
	""" The scope a span counts for: the assistant conversation, else the model of the task it works for. """
	if assistant in (session.id, session.parent):
		return ASSISTANT
	if parent is None:
		return span.model or "?"
	working = [task for task in parent.spans if task.start <= span.start] or parent.spans
	return working[-1].model or span.model or "?"


def summed(engine: str, scope: str, counted: list[tuple[Span, bool]], kind: str = "") -> Figures:
	""" The figures of spans, each with whether the next task typed corrects it. """
	spans = [span for span, _ in counted]
	return Figures(
		engine=engine, scope=scope, kind=kind, tasks=sum(span.task for span in spans),
		done=sum(span.task and not again for span, again in counted), corrections=sum(again for _, again in counted),
		replies=sum(span.replies for span in spans), tool_calls=sum(span.tool_calls for span in spans),
		errors=sum(span.errors for span in spans), shell_edits=sum(span.shell_edits for span in spans),
		read=sum(span.tokens.read for span in spans), input=sum(span.tokens.input for span in spans),
		write=sum(span.tokens.write for span in spans), output=sum(span.tokens.output for span in spans),
	)


def compare(before: Pass | None, now: Pass) -> str:
	""" The figures of a pass as one table per scope, beside those of the pass before with the change, the first one as the baseline.

	>>> row = Figures(engine=CODEX, scope="gpt", tasks=4, done=3, corrections=1, replies=9, tool_calls=20, errors=2,
	...     shell_edits=1, read=900, input=10, write=0, output=20)
	>>> print(compare(Pass("2026-12-14", [row]), Pass("2026-12-21", [row])).splitlines()[6])
	| Weighted tokens per task done | 667 (3) | 667 (3), +0 % |
	"""
	if before is None:
		lines = [tr(
			"Measures of this pass, the first one: the baseline of the next.",
			"Mesures de cette passe, la première : la référence des suivantes.",
		)]
	else:
		lines = [tr(f"Measures of this pass, against {before.day}.", f"Mesures de cette passe, face à celle du {before.day}.")]
	old = {(figures.engine, figures.scope): figures for figures in before.figures} if before else {}
	for figures in now.figures:
		lines += table(figures, old.get((figures.engine, figures.scope)), before)
	return "\n".join(lines)


def table(figures: Figures, was: Figures | None, before: Pass | None) -> list[str]:
	""" The table of a scope, with a column for the pass before when there is one. """
	names = {
		EVERY_SESSION: tr("every session", "toutes les sessions"),
		ASSISTANT: tr("the assistant conversation", "la conversation de l'assistante"),
	}
	title = f"**{figures.engine}, {names.get(figures.scope, figures.scope)}**"
	this = tr("This pass", "Cette passe")
	labels = [tr("Tasks done", "Tâches faites"), *(tr(row.english, row.french) for row in MEASURES)]
	now = column(figures)
	if before is None:
		return ["", title, f"| | {this} |", "|---|---|", *(f"| {label} | {value} |" for label, value in zip(labels, now, strict=True))]

	old = column(was) if was else ["-"] * len(labels)
	changes = ["", *(f", {change(row.value(was), row.value(figures))}" if was else "" for row in MEASURES)]
	return [
		"", title, f"| | {before.day} | {this} |", "|---|---|---|",
		*(f"| {label} | {then} | {value}{moved} |" for label, then, value, moved in zip(labels, old, now, changes, strict=True)),
	]


def column(figures: Figures) -> list[str]:
	""" The values of a scope's table for one pass, each ratio with the count it is computed from. """
	tasks = tr(f"{figures.done} of {figures.tasks}", f"{figures.done} sur {figures.tasks}")
	return [tasks, *(f"{amount(row.value(figures))} ({row.count(figures)})" for row in MEASURES)]


def amount(value: float) -> str:
	""" A count rounded to what a reader compares.

	>>> amount(3_320_000_000), amount(54_600), amount(666.7), amount(4.25), amount(0)
	('3.3 G', '55 k', '667', '4.2', '0')
	"""
	for unit, size in (("G", 1e9), ("M", 1e6), ("k", 1e3)):
		if value >= size:
			return f"{value / size:.{1 if value < 10 * size else 0}f} {unit}"
	return f"{value:.1f}" if value % 1 and value < 100 else f"{value:.0f}"


def change(before: float, now: float) -> str:
	return f"{(now - before) / before * 100:+.0f} %" if before else tr("new", "nouveau")

