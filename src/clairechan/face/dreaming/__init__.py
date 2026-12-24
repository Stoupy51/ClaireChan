""" Her night while the dream runs, and the morning after, as the user keeps or drops what it proposed. """
# Imports
import re
import threading

from PySide6.QtCore import QObject, QTimer, Signal

from clairechan.face import avatar as avatar_module
from clairechan.face.actions.agents.ending import Ending
from clairechan.face.actions.dream import memory, proposals
from clairechan.face.assistant import Assistant
from clairechan.face.bubble.choices import Choice, Keeping
from clairechan.face.dreaming.morning import Dawn, Kept
from clairechan.face.dreaming.night import Night
from clairechan.face.permission.view import escaped
from clairechan.face.presence import reading_ms
from clairechan.i18n import tr

# Constants
NIGHT_DELAY_MS: int = 1500
""" Time the announcement of the dream's start takes to come up, before the night falls around her. """
NIGHT_MS: int = 20_000
""" How long she sleeps on screen before she gives way to her pill, as during any long task. """
TITLE: re.Pattern[str] = re.compile(r"\[([^\]]+)\]\(([^)]+\.md)\)")


# Classes
class Dreams(QObject):
	""" The dream as she shows it: asleep while it runs, then the morning with its proposals. """
	dawned = Signal(object)
	""" The proposals of a dream that ended, by number, once read off the Qt thread. """
	decided = Signal(str, str)
	""" The user's click was applied: what she showed at once, and what became of each proposal. """

	def __init__(self, assistant: Assistant) -> None:
		super().__init__()
		self.assistant = assistant
		self.morning: dict[int, str] | None = None
		""" The proposals she has not told yet, waiting until nothing else needs her. """
		self.summaries: dict[int, str] = {}
		""" The proposals her bubble asks about. """
		self.unseen = False
		""" Whether her night is still to show, something else needing her when the dream started. """
		self.dawned.connect(self.on_dawn)
		self.decided.connect(self.on_decided)
		assistant.free.connect(self.on_free)

	def on_started(self) -> None:
		""" A dream runs: her pill wears the night, and the night falls around her once the launch is told. """
		self.assistant.presence.set_dreaming(dreaming=True)
		self.unseen = True
		QTimer.singleShot(NIGHT_DELAY_MS, self.fall_asleep)

	def fall_asleep(self) -> None:
		""" Shows her night, unless something else needs her or the dream is over. """
		presence, avatar = self.assistant.presence, self.assistant.avatar
		if not presence.dreaming or self.busy:
			return
		self.unseen = False
		self.assistant.appear("idle_blink", tr("Zzz... I'm dreaming.", "Zzz... je rêve."))
		avatar.scene = Night(avatar.now(), latest_memories())
		presence.stay(NIGHT_MS)

	@property
	def busy(self) -> bool:
		""" Whether something else needs her: a request she asks, the keys held, or a turn. """
		return self.assistant.asking or self.assistant.presence.listening or self.assistant.turn.busy

	def on_ended(self, ending: Ending) -> None:
		""" A sister session ended: when it is the dream, she reads its proposals and wakes. """
		if not ending.dream:
			return
		self.assistant.presence.set_dreaming(dreaming=False)
		# A dream that failed is told as any sister session
		if not ending.failed:
			threading.Thread(target=lambda: self.dawned.emit(proposals.summaries()), daemon=True).start()

	def on_dawn(self, summaries: dict[int, str]) -> None:
		self.morning = summaries
		if not self.busy:
			self.wake()

	def on_free(self) -> None:
		if self.morning is not None:
			self.wake()
		elif self.unseen:
			self.fall_asleep()

	def wake(self) -> None:
		""" The sun rises, and she asks whether to keep what she dreamt of, until a button or her cross answers. """
		assert self.morning is not None
		self.summaries, self.morning = self.morning, None
		count = len(self.summaries)
		if count == 1:
			dreamt = tr("I dreamt of 1 new rule.", "J'ai rêvé d'une nouvelle règle.")
			question = tr("Keep it?", "Je la garde ?")
		else:
			dreamt = tr(f"I dreamt of {count} new rules.", f"J'ai rêvé de {count} nouvelles règles.")
			question = tr("Keep them?", "Je les garde ?")
		if not count:
			dreamt, question = tr("I dreamt, and found nothing new to keep.", "J'ai rêvé, sans rien trouver de nouveau à garder."), ""

		listed = "\n".join(f"- {escaped(summary)}" for summary in self.summaries.values())
		avatar_module.chime("done")
		self.assistant.appear("happy", f"{dreamt} {question}\n\n{listed}".strip())
		avatar = self.assistant.avatar
		avatar.scene = Dawn(avatar.now())
		if count:
			numbers = tuple(self.summaries)
			avatar.bubble.offer((
				Choice(tr("Keep", "Garder"), Keeping(numbers=numbers, kept=True), filled=True),
				Choice(tr("Drop", "Jeter"), Keeping(numbers=numbers, kept=False)),
			))
			self.assistant.presence.dismiss.stop()
		else:
			self.assistant.presence.stay(reading_ms(dreamt))
		# Without the question, which her ears would take no spoken answer to
		self.assistant.say_aloud(dreamt)

	def decide(self, picked: Keeping) -> None:
		""" A button of the morning was clicked: she shows it at once, then applies it off the Qt thread, as git may push. """
		avatar = self.assistant.avatar
		dawn = avatar.scene
		if picked.kept:
			shown = tr("Kept, thank you!", "C'est gardé, merci !")
			self.assistant.appear("thanks", shown)
			if isinstance(dawn, Dawn):
				avatar.scene = Kept(dawn, avatar.now(), tuple(self.summaries.values()))
		else:
			shown = tr("Dropped: the next dream knows.", "Jeté, le prochain rêve le saura.")
			self.assistant.appear("idle", shown)
		self.assistant.presence.stay(reading_ms(shown))
		threading.Thread(target=lambda: self.decided.emit(shown, settle(picked)), daemon=True).start()

	def on_decided(self, shown: str, outcome: str) -> None:
		said = " ".join(outcome.splitlines())
		self.assistant.turn.note(tr(
			f"The user answered the dream's proposals with a button: {said}",
			f"L'utilisateur a répondu aux propositions du rêve avec un bouton : {said}",
		))
		avatar = self.assistant.avatar
		# Unless something else took her bubble meanwhile
		if avatar.bubble.source == shown:
			avatar.set_expression(avatar.expression, bubble=escaped(outcome))
			self.assistant.presence.stay(reading_ms(outcome))


# Functions
def settle(picked: Keeping) -> str:
	""" Applies or refuses each proposal, and tells what became of them, a line each. """
	return "\n".join(
		proposals.apply(str(number)) if picked.kept else proposals.reject(str(number), "") for number in picked.numbers
	)


def latest_memories() -> tuple[str, ...]:
	""" The titles the index gives the memories written last, the four cards of her night. """
	folder = memory.REPO / "memory"
	index = folder / "MEMORY.md"
	if not index.is_file():
		return ()
	titles = {file: title for title, file in TITLE.findall(index.read_text(encoding="utf-8"))}
	written = sorted(folder.glob("*.md"), key=lambda path: path.stat().st_mtime, reverse=True)
	return tuple(titles[path.name] for path in written if path.name in titles)[:4]

