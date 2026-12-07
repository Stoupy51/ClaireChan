""" Claude's questions answered by voice, one after the other: an option by its label or its number, "other" and then the
answer in the user's own words, or "no" to talk them over instead. """
# Imports
import re
import unicodedata
from dataclasses import dataclass, field

from clairechan.agents.permission import Question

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
		"4 quatre four fourth quatrieme",
	), start=1)
	for word in words.split()
}
""" The words that name an option by its place, Claude Code offering four at most. """


# Classes
@dataclass
class Questionnaire:
	""" The questions of one call and the answers heard so far, filled in as the user speaks. """
	questions: list[Question]
	answers: dict[str, str] = field(default_factory=dict[str, str])
	""" The answer to each question answered, by its text, as Claude Code takes them. """
	dictating: bool = False
	""" Whether the user said "other", so that their next sentence is the answer to the current question. """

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
			self.answers[question["question"]] = text.strip()
			return True
		if other := OTHER.fullmatch(text):
			if said := other["text"].strip():
				self.answers[question["question"]] = said
			else:
				self.dictating = True
			return True
		if not (labels := picked(text, question)):
			return False
		self.answers[question["question"]] = ", ".join(labels)
		return True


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
		places = {NUMBERS[word] for word in said.split() if word in NUMBERS and NUMBERS[word] <= len(labels)}
		named = [labels[place - 1] for place in sorted(places)]
	return named if question["multiSelect"] or len(named) == 1 else []


def folded(text: str) -> str:
	""" Lowercase words without accents or punctuation, as Whisper may write a label either way.

	>>> folded("Première, l'idée !")
	'premiere l idee'
	"""
	plain = "".join(char for char in unicodedata.normalize("NFKD", text) if not unicodedata.combining(char))
	return " ".join(re.findall(r"\w+", plain.lower()))

