""" Claude's questions answered by voice, one after the other: an option by its label or its number, "other" and then the
answer in the user's own words, or "no" to talk them over instead. """
# Imports
import re
import unicodedata
from dataclasses import dataclass, field

from clairechan.conversations.permission import Question

# Constants
OTHER: re.Pattern[str] = re.compile(
	r"\W*(?:autre(?: chose| réponse)?|other|something else)\b\W*(?P<text>.*)", re.IGNORECASE | re.DOTALL,
)
""" "Other", alone to dictate the answer next, or followed by it in the same sentence. """
CHAT: re.Pattern[str] = re.compile(
	r"\W*(?:(?:on )?en (?:discuter|parler)|(?:on en )?(?:discute|parle)|discutons|parlons-en|chat about (?:it|this)|let's talk)\W*",
	re.IGNORECASE,
)
""" Asking to talk the questions over, which refuses them as "no" does. """
NUMBERS: dict[str, int] = {
	word: number
	for number, words in enumerate((
		"1 un une one first premier premiere", "2 deux two second deuxieme seconde", "3 trois three third troisieme",
		"4 quatre four fourth quatrieme", "5 cinq five fifth cinquieme", "6 six sixth sixieme",
	), start=1)
	for word in words.split()
}
""" The words that name a choice by its place: Claude Code offers four options at most, then come Other and Chat about this. """


# Classes
# Fills as the user's answers are heard
@dataclass
class Questionnaire:
	""" The questions of one call and the answers heard so far, filled in as the user speaks. """
	questions: list[Question]
	answers: dict[str, str] = field(default_factory=dict[str, str])
	""" The answer to each question answered, by its text, as Claude Code takes them. """
	picks: set[str] = field(default_factory=set[str])
	""" The labels picked so far for the current question, when it takes several. """
	dictating: bool = False
	""" Whether the user chose Other, so that their next sentence is the answer to the current question. """

	@property
	def current(self) -> Question:
		return self.questions[len(self.answers)]

	@property
	def done(self) -> bool:
		return len(self.answers) == len(self.questions)

	def hear(self, text: str) -> bool:
		""" Takes a sentence as the answer to the current question, and tells whether it was one.

		>>> asked = Questionnaire([{"header": "", "question": "Color?", "multiSelect": False, "options": [
		... 	{"label": "Dark red", "description": ""}, {"label": "Red", "description": ""}]}])
		>>> asked.hear("Je ne sais pas."), asked.hear("Le rouge foncé, enfin dark red."), asked.answers
		(False, True, {'Color?': 'Dark red'})
		"""
		question = self.current
		if self.dictating:
			self.dictating = False
			self.answer(text.strip())
			return True
		if other := OTHER.fullmatch(text):
			if said := other["text"].strip():
				self.answer(said)
			else:
				self.dictating = True
			return True
		if labels := picked(text, question):
			self.picks.update(labels)
			self.answer()
			return True
		self.dictating = places(text) == {len(question["options"]) + 1}
		return self.dictating

	def click(self, place: int) -> None:
		""" Takes a click on a choice of the current question, by its place from 0: Other, after the options, or an option,
		which answers a question that takes one. A second click takes back Other, or an option of a question that takes several.

		>>> asked = Questionnaire([{"header": "", "question": "Checks?", "multiSelect": True, "options": [
		... 	{"label": "Tests", "description": ""}, {"label": "Lint", "description": ""}]}])
		>>> asked.click(1), asked.click(0), asked.click(1), asked.click(2), asked.hear("Les types."), asked.answers
		(None, None, None, None, True, {'Checks?': 'Tests, Les types.'})
		"""
		question = self.current
		if place == len(question["options"]):
			self.dictating = not self.dictating
			return
		self.picks ^= {question["options"][place]["label"]}
		if not question["multiSelect"]:
			self.answer()

	def answer(self, *said: str) -> None:
		""" Answers the current question with the labels picked, in the order of the options, then what the user `said`. """
		labels = [option["label"] for option in self.current["options"] if option["label"] in self.picks]
		self.answers[self.current["question"]] = ", ".join([*labels, *said])
		self.picks.clear()

	def chats(self, text: str) -> bool:
		""" Whether a sentence asks to talk the questions over: in words, or by the number that follows Other.

		>>> asked = Questionnaire([
		... 	{"header": "", "question": "", "multiSelect": False, "options": [{"label": "A", "description": ""}]}])
		>>> asked.chats("On en discute."), asked.chats("La trois."), asked.chats("La deux.")
		(True, True, False)
		"""
		if self.dictating:
			return False
		return bool(CHAT.fullmatch(text)) or places(text) == {len(self.current["options"]) + 2}


# Functions
def picked(text: str, question: Question) -> list[str]:
	""" The labels of the options a sentence names, by their label or else by their number, in their order.
	It gives none when the sentence names none, or names several for a question that takes one.

	>>> question: Question = {"header": "", "question": "", "multiSelect": True, "options": [
	... 	{"label": "Tests", "description": ""}, {"label": "Docs", "description": ""}, {"label": "Lint", "description": ""}]}
	>>> picked("les docs", question), picked("La 1 et la troisième.", question), picked("aucune", question)
	(['Docs'], ['Tests', 'Lint'], [])
	>>> picked("la 1 et la 3", question | {"multiSelect": False})
	[]
	"""
	said = f" {folded(text)} "
	labels = [option["label"] for option in question["options"]]
	named = [label for label in labels if f" {folded(label)} " in said]
	named = [label for label in named if not any(label != longer and folded(label) in folded(longer) for longer in named)]
	if not named:
		named = [labels[place - 1] for place in sorted(places(text)) if place <= len(labels)]
	return named if question["multiSelect"] or len(named) == 1 else []


def places(text: str) -> set[int]:
	""" The places of the choices a sentence names by their number.

	>>> sorted(places("La 1 et la troisième, pas la cinquième."))
	[1, 3, 5]
	"""
	return {NUMBERS[word] for word in folded(text).split() if word in NUMBERS}


def folded(text: str) -> str:
	""" Lowercase words without accents or punctuation, as Whisper may write a label either way.

	>>> folded("Première, l'idée !")
	'premiere l idee'
	"""
	plain = "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))
	return " ".join(re.findall(r"\w+", plain.lower()))

