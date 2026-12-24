""" The permission requests her face asks: the one she asks aloud, those that wait their turn, and those that stay open.

A request she asks takes a spoken answer for `permission_voice_s` once her voice has said it.
Then she takes no answer to it and asks the next one, while it stays open:
the phone answers it, or a click on her asks it again.
The core decides what an open request becomes, and tells her when it ends.
"""
# Imports
import logging
import time
from collections import deque
from collections.abc import Callable

from PySide6.QtCore import QObject, QTimer, Signal

from clairechan.config import Config
from clairechan.conversations.permission import QUESTION_TOOL, questions_of
from clairechan.face.actions.agents.service import describe_tool
from clairechan.face.bubble.choices import Choice, Option, Permit, Picked
from clairechan.face.permission.questions import Questionnaire
from clairechan.face.permission.view import bubble_markdown, question_markdown
from clairechan.i18n import tr
from clairechan.link import PEER, to_core, to_face

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
type Verdict = bool | dict[str, str]
""" The answer to a permission request: allowed or refused, or the answers to Claude's questions by their text, which allow it. """
SPEECH_WAIT_MS: int = 20_000
""" How long her voice may take to start saying a permission request, translated first, before the user may answer it anyway. """


# Classes
class Asker(QObject):
	""" Asks the requests of her sessions in turn, and keeps those her voice stopped taking an answer to. """
	asked = Signal(str, str)
	""" She asks, or asks again: what her bubble shows and what her voice says. """
	closed = Signal(str, str)
	""" She stops asking a request: the expression and the bubble that say why. """
	settled = Signal()
	""" She asks nothing any more, or asks the next request: the commands that waited may go. """
	opened = Signal(int)
	""" How many requests stay open. """

	def __init__(self, config: Config, pointed: Callable[[], bool]) -> None:
		super().__init__()
		self.config = config
		self.pointed = pointed
		""" Whether the mouse is on her or on her bubble. """
		self.pending: to_face.Permission | None = None
		""" The request she asks, whose answer she takes. """
		self.questionnaire: Questionnaire | None = None
		""" Claude's questions she asks with the pending request, None when it waits for a yes or no. """
		self.waiting: deque[to_face.Permission] = deque()
		""" The requests that came while she asked another one, asked in turn. """
		self.open: dict[int, to_face.Permission] = {}
		""" The requests her voice takes no answer to, by their number: a click on her asks the first one again. """
		self.answer_from = 0.0
		""" From when, in `time.monotonic` seconds, a spoken answer reaches the pending request: once her voice has said it. """
		self.window = QTimer(self, singleShot=True)
		self.window.timeout.connect(self.on_window_end)

	def on_request(self, request: to_face.Permission) -> None:
		""" The core gives her a request: she asks it aloud, or after those before it. A face that started again gets the ones
		it had asked, which it only shows as open. """
		if request.open:
			self.open[request.request] = request
			self.opened.emit(len(self.open))
		elif self.pending:
			self.waiting.append(request)
		else:
			self.ask(request)

	def reask(self) -> bool:
		""" Asks the first open request again, as a click on her asks, and says whether there was one. """
		if self.pending or not self.open:
			return False
		request = self.open.pop(next(iter(self.open)))
		self.opened.emit(len(self.open))
		self.ask(request)
		return True

	def ask(self, request: to_face.Permission) -> None:
		""" Shows a request, which her voice says, and has her ears listen for the answer. """
		LOG.info("Permission asked: %s", describe_tool(request.tool, request.input))
		self.pending = request
		questions = questions_of(request.input) if request.tool == QUESTION_TOOL else []
		self.questionnaire = Questionnaire(questions) if questions else None
		if self.questionnaire:
			self.ask_question(self.questionnaire)
		else:
			if request.title:
				intro = tr(f"I need your OK, in {request.title}:", f"J'ai besoin de ton accord, dans {request.title} :")
			else:
				intro = tr("I need your OK:", "J'ai besoin de ton accord :")
			shown = f"{intro}\n\n{bubble_markdown(request.tool, request.input)}\n\n{tr('Say yes or no.', 'Dis oui ou non.')}"
			# The same words each time, so their translation and sound are kept rather than made again
			self.asked.emit(shown, tr("I need your OK: say yes or no.", "J'ai besoin de ton accord : dis oui ou non."))
		self.wait_for_answer()
		PEER.send(to_core.Asking(on=True, questions=bool(questions)))

	def ask_question(self, asked: Questionnaire) -> None:
		""" Shows the question the user has not answered yet, and says that she asks one. """
		LOG.info("Question %s of %s asked", len(asked.answers) + 1, len(asked.questions))
		if asked.answers:
			said = tr("Next question.", "Question suivante.")
		else:
			said = tr("I have a question: say an option, other, or no.", "J'ai une question : dis une option, autre, ou non.")
		self.asked.emit(self.question_shown(asked), said)

	def question_shown(self, asked: Questionnaire) -> str:
		""" The question the user has not answered yet, the first one under the name of the conversation that asks it. """
		shown = question_markdown(asked.current, len(asked.answers) + 1, len(asked.questions), asked.picks)
		title = self.pending.title if self.pending and not asked.answers else ""
		return tr(f"In {title}:\n\n{shown}", f"Dans {title} :\n\n{shown}") if title else shown

	def wait_for_answer(self) -> None:
		""" The answer counts from once her voice has said what she asks, or from its showing when her voice is off. """
		self.start_window(SPEECH_WAIT_MS if self.config.speaks else 0)

	def start_window(self, delay_ms: int) -> None:
		""" The answer counts from `delay_ms` on, until `permission_voice_s` later, so that a word said before her voice finished,
		or long after, never answers the request. """
		self.answer_from = time.monotonic() + delay_ms / 1000
		self.window.start(delay_ms + round(1000 * self.config.permission_voice_s))

	def on_speaking(self, spoken_s: float) -> None:
		""" Her voice says a line that lasts `spoken_s`: while she asks, the time to answer starts once she has said it. """
		if self.pending:
			self.start_window(round(1000 * spoken_s))

	def on_verdict(self, verdict: Verdict) -> None:
		""" The user said yes or no to the request she asks, or answered all of Claude's questions. """
		if not self.pending:
			return
		if time.monotonic() < self.answer_from:
			LOG.info("Answer ignored, heard before she finished asking: %s", "allowed" if verdict else "refused")
			return
		LOG.info("Permission answered: %s", "allowed" if verdict else "refused")
		number, self.pending = self.pending.request, None
		if isinstance(verdict, dict):
			PEER.send(to_core.Verdict(request=number, allowed=True, answers=verdict))
		else:
			PEER.send(to_core.Verdict(request=number, allowed=verdict))
		if verdict:
			self.closed.emit("thanks", tr("Thanks!", "Merci !"))
		elif self.questionnaire:
			self.closed.emit("idle", tr("All right, let's talk it over.", "D'accord, on en discute."))
		else:
			self.closed.emit("idle", tr("Got it, I'll leave it alone.", "Compris, je n'y touche pas."))
		self.settle()

	def choices(self) -> tuple[Choice, ...]:
		""" The buttons under what she asks: yes and no, or for a question the one that sends the options picked,
		or that goes back to them from Other. A question that takes one option has none, the click on it being the answer. """
		if not self.pending:
			return ()
		number, asked = self.pending.request, self.questionnaire
		if not asked:
			return (
				Choice(tr("Yes", "Oui"), Permit(request=number, allowed=True), filled=True),
				Choice(tr("No", "Non"), Permit(request=number, allowed=False)),
			)

		if asked.dictating:
			return (Choice(tr("Back", "Retour"), Option(request=number, place=len(asked.current["options"]))),)
		if asked.current["multiSelect"]:
			return (Choice(tr("Send", "Envoyer"), Permit(request=number, allowed=True), filled=bool(asked.picks)),)
		return ()

	def options(self) -> tuple[Picked, ...]:
		""" What a click on each choice of the question she shows picks: its options, Other, then Chat about this, which refuses. """
		if not (self.pending and self.questionnaire) or self.questionnaire.dictating:
			return ()
		number, count = self.pending.request, len(self.questionnaire.current["options"])
		return (*(Option(request=number, place=place) for place in range(count + 1)), Permit(request=number, allowed=False))

	def on_click(self, request: int, *, allowed: bool) -> None:
		""" A button of her bubble answers the request it was drawn for, at once: a click is never heard by mistake. """
		if not self.pending or self.pending.request != request:
			return
		self.answer_from = 0.0
		asked = self.questionnaire
		if not (asked and allowed):
			self.on_verdict(verdict=allowed)
		elif asked.picks:
			asked.answer()
			self.go_on(asked)

	def on_option(self, request: int, place: int) -> None:
		""" A click on a choice of the question she asks answers it, or ticks it when the question takes several. """
		asked = self.questionnaire
		if not (asked and self.pending and self.pending.request == request):
			return
		self.answer_from = 0.0
		answered = len(asked.answers)
		asked.click(place)
		if asked.dictating or len(asked.answers) > answered:
			self.go_on(asked)
		else:
			self.asked.emit(self.question_shown(asked), "")
			self.start_window(0)

	def on_reply(self, text: str) -> None:
		""" A sentence said while she asks Claude's questions: the answer to the one shown, a refusal to talk them over, or
		neither, which she lets pass. """
		asked = self.questionnaire
		if not (self.pending and asked) or time.monotonic() < self.answer_from:
			return
		if asked.chats(text) or (not asked.dictating and self.config.deny.fullmatch(text)):
			self.on_verdict(verdict=False)
		elif asked.hear(text):
			self.go_on(asked)
		else:
			LOG.info("Heard no answer to her question")

	def go_on(self, asked: Questionnaire) -> None:
		""" After an answer to a question: listens for the words of Other, asks the next question, or gives the answers. """
		if asked.dictating:
			shown = tr("I'm listening: say your answer.", "Je t'écoute : dis ta réponse.")
			self.asked.emit(shown, tr("I'm listening.", "Je t'écoute."))
			self.wait_for_answer()
		elif not asked.done:
			self.ask_question(asked)
			self.wait_for_answer()
		else:
			self.on_verdict(asked.answers)

	def on_window_end(self) -> None:
		""" Her voice takes no answer to the request she asks any more: it stays open, and she asks the next one.
		A question under the mouse gets another window, as the user may still be reading it. """
		if not self.pending:
			return
		if self.questionnaire and self.pointed():
			self.start_window(0)
			return
		request, self.pending = self.pending, None
		LOG.info("Permission %s takes no spoken answer, left open", request.request)
		self.open[request.request] = request
		PEER.send(to_core.Verdict(request=request.request, allowed=None))
		self.opened.emit(len(self.open))
		self.closed.emit("idle", tr("No answer yet.", "Pas encore de réponse."))
		self.settle()

	def on_settled(self, number: int) -> None:
		""" A request was answered on another device, such as the phone. """
		self.drop(number, tr("Answered from your phone.", "Répondu depuis ton téléphone."))

	def on_expired(self, number: int, *, left_open: bool) -> to_face.Permission | None:
		""" A request stops being asked, refused or left open in Claude Code's dialog, which takes the keys until it is answered
		on another device. Gives the request, if she knew it. """
		if left_open:
			bubble = tr(
				"No answer: answer it in the session or on your phone.",
				"Pas de réponse : réponds dans la session ou sur ton téléphone.",
			)
		else:
			bubble = tr("No answer, so I refused it.", "Pas de réponse, alors j'ai refusé.")
		return self.drop(number, bubble, tell_open=True)

	def on_tool_done(self, tool: str, tool_input: dict[str, object]) -> None:
		""" The tool call she asks about ran, so that it was answered elsewhere: she thanks, and stops asking. """
		if self.pending and (tool, tool_input) == (self.pending.tool, self.pending.input):
			self.pending = None
			self.closed.emit("thanks", tr("Thanks!", "Merci !"))
			self.settle()

	def drop(self, number: int, bubble: str, *, tell_open: bool = False) -> to_face.Permission | None:
		""" Drops a request settled without her, with a bubble that says why when it is the one she asked, or an open one while
		she asks none and `tell_open`: she then has nothing else on her bubble. """
		if self.pending and self.pending.request == number:
			request, self.pending = self.pending, None
			self.closed.emit("idle", bubble)
			self.settle()
			return request
		if request := self.open.pop(number, None):
			self.opened.emit(len(self.open))
			if tell_open and not self.pending:
				self.closed.emit("idle", bubble)
			return request
		if request := next((waiting for waiting in self.waiting if waiting.request == number), None):
			self.waiting.remove(request)
		return request

	def settle(self) -> None:
		""" Nothing is asked any more: the next request is, and the commands that waited for the answer may go. """
		self.window.stop()
		self.questionnaire = None
		PEER.send(to_core.Asking(on=False))
		if self.waiting:
			self.ask(self.waiting.popleft())
		self.settled.emit()

