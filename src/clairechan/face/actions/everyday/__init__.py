""" Everyday help: a timer, the weather and a Google search. """
# Imports
import webbrowser
from urllib.parse import quote_plus

from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.face.actions.everyday import weather
from clairechan.face.actions.everyday.alarms import ALARMS
from clairechan.i18n import tr

# Constants
UNITS: dict[str, int] = {"s": 1, "m": 60, "h": 3600}
""" Seconds in a unit of time, by its first letter. """
GROUP: Group = Group("everyday", "Timers, weather and search", remote=True)
ACTIONS: list[Action] = [
	Action(
		name="timer",
		description="Rings after a while, with a sound and a message, and says what the timer is for when given.",
		phrases=r"(?:(?:mets|lance|démarre|règle|programme|set|start) )?(?:un |a )?(?:minuteur|timer)(?: de| pour| of| for)?"
		r" (?P<amount>\d+(?:[.,]\d+)?) ?(?P<unit>secondes?|seconds?|sec|s|minutes?|min|heures?|hours?|h)?",
		run=lambda arguments: set_timer(arguments.get("amount") or "0", arguments.get("unit") or "m", arguments.get("label") or ""),
		parameters={
			"amount": Parameter("How long.", kind="number", required=True),
			"unit": Parameter("minutes by default.", choices=("seconds", "minutes", "hours")),
			"label": Parameter("What it is for."),
		},
	),
	Action(
		name="weather",
		description="The weather now and for the day in a city.",
		phrases=r"(?:(?:quelle est|donne-moi|dis-moi|what's|what is|tell me) )?(?:la météo|the weather|quel temps (?:fait-il|il fait))"
		r"(?: (?:à|a|de|pour|sur|in|at) (?P<city>.+))?",
		run=lambda arguments: forecast(arguments.get("city") or ""),
		parameters={"city": Parameter("Name of the city.", required=True)},
		threaded=True,
	),
	Action(
		name="google",
		description="Searches Google in the user's default browser.",
		# As Whisper may spell "Google" in either language
		phrases=r"g(?:o+|ou)gle[\s,.:;!?]+(?P<query>.+)",
		run=lambda arguments: google(arguments.get("query") or ""),
		spoken_only=True,
	),
]


# Functions
def set_timer(amount: str, unit: str, label: str) -> str:
	""" Starts a timer of `amount` of the unit starting with the letter of `unit`, and says how long it runs. """
	seconds = round(float(amount.replace(",", ".")) * UNITS[unit[0].lower()])
	ALARMS.start(seconds, label)
	hours, rest = divmod(seconds, 3600)
	minutes, secs = divmod(rest, 60)
	duration = " ".join(f"{value} {name}" for value, name in ((hours, "h"), (minutes, "min"), (secs, "s")) if value) or "0 s"
	return tr(f"{duration} timer started.", f"Minuteur de {duration} lancé.")


def google(query: str) -> str:
	webbrowser.open(f"https://www.google.com/search?q={quote_plus(query)}")
	return tr(f"Searching Google for: {query}", f"Je cherche sur Google : {query}")


def forecast(city: str) -> str:
	if not city:
		return tr("Tell me the city.", "Dis-moi la ville.")
	return weather.forecast(city)

