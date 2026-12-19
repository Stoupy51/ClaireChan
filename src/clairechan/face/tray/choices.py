""" The rows of the tray menu that pick one value among several, such as the session's model, effort and advisor. """
# Imports
from collections.abc import Callable

from clairechan.claude_code import ADVISORS, EFFORTS, VERSIONS
from clairechan.config import Config
from clairechan.conversations.accounts import Pool
from clairechan.face.menu.rows import Choice, Row

# Constants
EFFORT_CHOICES: tuple[tuple[str, str], ...] = (
	("", "Default effort"), *zip(EFFORTS, ("Low", "Medium", "High", "Extra (xhigh)", "Max"), strict=True),
)
ADVISOR_CHOICES: tuple[tuple[str, str], ...] = (("", "None"), *((model, f"{model.title()} {VERSIONS[model]}") for model in ADVISORS))
""" The efforts and advisors of the session the menu offers, with the texts of the hub's menu. """


# Functions
def offered(current: str, known: tuple[tuple[str, str], ...]) -> tuple[tuple[str, ...], tuple[str, ...], int]:
	""" The values a choice offers, their texts, and the index of `current`, added at the end when the menu does not list it,
	as a full model name written in the config.

	>>> offered("claude-opus-5-5", (("opus", "Opus"),))[1:]
	(('Opus', 'claude-opus-5-5'), 1)
	"""
	values, labels = (tuple(value for value, _ in known), tuple(label for _, label in known))
	if current not in values:
		values, labels = (*values, current), (*labels, current)
	return values, labels, values.index(current)


def session_choices(save: Callable[[str, str], None], config: Config) -> list[Row]:
	""" The model, effort and advisor of her session, then the model of her sister sessions, each saved as a setting of its own. """
	models = tuple((model, f"{model.title()} {VERSIONS[model]}" if model in VERSIONS else model) for model in Pool.load().models)
	return [
		picker(save, "Session model", "\ue99a", "model", config.model, models),
		picker(save, "Session effort", "\ue9d9", "effort", config.effort, EFFORT_CHOICES),
		picker(save, "Session advisor", "\ue8f1", "advisor", config.advisor, ADVISOR_CHOICES),
		picker(save, "Agent model", "\ue7ad", "agent_model", config.agent_model, models),
	]


def picker(
	save: Callable[[str, str], None], label: str, glyph: str, key: str, current: str, known: tuple[tuple[str, str], ...],
) -> Choice:
	values, labels, index = offered(current, known)
	return Choice(label, glyph, labels, index, lambda picked: save(key, values[picked]))

