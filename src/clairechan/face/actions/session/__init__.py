""" Her own session: stopped, restarted, switched to another model, compacted, and how much of its context and plan it used.

`Assistant.run_action` carries out what touches the session itself; these actions only say what she does.
"""
# Imports
from collections.abc import Mapping

from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.face.actions.session import claude
from clairechan.i18n import tr

# Constants
MODELS: tuple[str, ...] = ("opus", "sonnet", "haiku")
""" The models of `/model` she switches to by name. """
GROUP: Group = Group("session", "Her session", vital=True)
ACTIONS: list[Action] = [
	Action(
		name="stop_all",
		description="Stops the running request, its agents and the queued ones, restarting the session if need be. Only if asked.",
		phrases=r"(?:stop|arrête|stoppe|annule)(?: (?:tout|ça|everything|it))?(?: (?:maintenant|now))?",
		run=lambda _: tr("Stopping everything, starting over.", "J'arrête tout, je repars de zéro."),
	),
	Action(
		name="restart_app",
		description="Quits and starts the whole app again on the same conversation, as it does by itself for a change to the code "
		"of its session or its voice. Only when a change did not apply, or the app is stuck.",
		phrases=r"(?:redémarre|relance)(?:-toi| (?:l'appli|l'application|claire-?chan))|restart (?:yourself|the app)",
		run=lambda _: tr("Restarting myself.", "Je me redémarre."),
	),
	Action(
		name="model",
		description="Switches the model this session answers with, once the current request is done.",
		phrases=r"(?:passe|bascule|switch|mets-toi)(?: en| sur| to)?(?: mode)? (?P<model>" + "|".join(MODELS) + ")",
		run=lambda arguments: tr(f"Switching to {model}.", f"Je passe en {model}.") if (model := chosen_model(arguments))
		else tr(f"Pick {', '.join(MODELS)}.", f"Choisis {', '.join(MODELS)}."),
		parameters={"model": Parameter("The model to switch to.", required=True, choices=MODELS)},
	),
	Action(
		name="compact",
		description="Types /compact into this session once its current request is done, to free its context.",
		phrases=r"(?:compacte|compact)(?: (?:la conversation|le contexte|la session|toi|the conversation|the session))?",
		run=lambda _: tr("Compacting the conversation.", "Je compacte la conversation."),
	),
	Action(
		name="context",
		description="How full the context window of this session is: its model and its tokens.",
		phrases=r"(?:(?:quel est|montre-moi|donne-moi|affiche|what's|show me) )?(?:le |the )?contexte?(?: de la session| usage)?",
		run=lambda _: claude.context(),
		threaded=True,
	),
	Action(
		name="plan_usage",
		description="How much of the Claude subscription's 5-hour window and weekly limit is used, and when they reset.",
		phrases=r"(?:(?:quel est|montre-moi|donne-moi|affiche|what's|show me) )?(?:mon |l'|my |the )?(?:plan )?usage(?: du forfait)?",
		run=lambda _: claude.plan_usage(),
		threaded=True,
	),
]


# Functions
def chosen_model(arguments: Mapping[str, str | None]) -> str | None:
	""" The model the arguments name, None when it is not one of `MODELS`.

	>>> chosen_model({"model": "Opus"}), chosen_model({"model": "gpt"})
	('opus', None)
	"""
	model = (arguments["model"] or "").lower()
	return model if model in MODELS else None

