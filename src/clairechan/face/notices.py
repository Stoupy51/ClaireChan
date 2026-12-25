""" What she tells on her own, as the app, the session, the hub or a timer has news for her. """
# Imports
import logging

from clairechan.conversations.permission import QUESTION_TOOL, questions_of
from clairechan.face import avatar as avatar_module
from clairechan.face.actions.agents.ending import Ending
from clairechan.face.assistant import Assistant
from clairechan.face.permission.view import bubble_markdown, escaped
from clairechan.face.presence import HEARD_MS, reading_ms
from clairechan.hub_protocol.to_hub import Asked
from clairechan.i18n import tr

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Functions
def tell_unheard(assistant: Assistant) -> None:
	""" Whisper did not transcribe what the keys held in time, most often as another program saturates the GPU. """
	said = tr(
		"I couldn't transcribe that in time, the graphics card seems busy: say it again in a moment.",
		"Je n'ai pas pu transcrire à temps, la carte graphique a l'air occupée : redis-le-moi dans un instant.",
	)
	assistant.appear("sad", bubble=said)
	assistant.presence.stay(reading_ms(said))


def tell_alarm(assistant: Assistant, label: str) -> None:
	avatar_module.chime("done")
	done = tr(f"Your timer is done: {label}.", f"Ton minuteur est terminé : {label}.")
	assistant.appear("present", bubble=done if label else tr("Your timer is done.", "Ton minuteur est terminé."))
	assistant.presence.stay(HEARD_MS)


def tell_background(assistant: Assistant, title: str, reply: str, *, failed: bool) -> None:
	""" Another conversation than the one her voice talks to ended its turn: she tells it, unless she waits for an answer. """
	LOG.info("Conversation %s ended its turn: %s", title, reply)
	if assistant.asking:
		return
	avatar_module.chime("done")
	assistant.appear("sad" if failed else "present", bubble=f"{title}\n{reply}")
	assistant.presence.stay(reading_ms(reply))
	assistant.say_aloud(tr(f"{title} is done.", f"{title} : c'est fini."))


def tell_sister_ended(assistant: Assistant, ending: Ending) -> None:
	""" A sister session ended: she tells the user its report, read without her session, unless the user drove it themselves. """
	assistant.turn.on_sister_ended(ending)
	# The dream that did not fail is told by her morning, `dreaming.Dreams.on_ended`
	if ending.quiet or assistant.asking or (ending.dream and not ending.failed):
		return
	avatar_module.chime("done")
	assistant.appear("sad" if ending.failed else "present", bubble=ending.shown)
	assistant.presence.stay(reading_ms(ending.shown))
	assistant.say_aloud(ending.spoken)


def tell_sister_asks(assistant: Assistant, name: str, request: Asked) -> None:
	""" A sister session waits for the user's answer, which the hub's devices take: she tells it, unless she asks one herself. """
	LOG.info("The sister session %s asks: %s", name, request.tool)
	if assistant.asking:
		return
	tool_input = request.input or {}
	if questions := questions_of(tool_input) if request.tool == QUESTION_TOOL else []:
		said = tr(f"{name} has a question for you.", f"{name} te pose une question.")
		asked = "\n\n".join(f"**{escaped(question['header'])}** : {escaped(question['question'])}" for question in questions)
	else:
		said = tr(f"{name} needs your OK.", f"{name} a besoin de ton accord.")
		asked = bubble_markdown(request.tool, tool_input)
	shown = f"{said}\n\n{asked}\n\n{tr('Answer it on the hub.', 'Réponds-lui sur le hub.')}"
	avatar_module.chime("done")
	assistant.appear("present", bubble=shown)
	assistant.presence.stay(reading_ms(shown))
	assistant.say_aloud(said)


def tell_account_switched(assistant: Assistant, account: str) -> None:
	said = tr(
		f"This account reached its limits: I'm going on with the account {account}.",
		f"Ce compte a atteint ses limites : je continue avec le compte {account}.",
	)
	assistant.appear("present", bubble=said)
	assistant.presence.stay(reading_ms(said))


def tell_stopped(assistant: Assistant) -> None:
	""" The turn was stopped from another device: she shows it ended, and sends what waited. """
	assistant.turn.end()
	assistant.appear("present", bubble=tr("Stopped.", "Arrêtée."))
	assistant.presence.stay(HEARD_MS)
	assistant.turn.flush()


def tell_session_lost(assistant: Assistant) -> None:
	""" Claude Code stopped by itself and was started again: what it was running is gone. """
	assistant.turn.agents.clear()
	assistant.on_failure(tr("my Claude session stopped, I started it again", "ma session Claude s'est arrêtée, je l'ai relancée"))


def tell_session_stuck(assistant: Assistant, screen: str) -> None:
	""" The hidden session took no prompt, held by what its screen shows, a dialog the user never sees. """
	LOG.warning("The session is stuck on:\n%s", screen)
	said = tr(
		"My Claude session is not taking your requests, its hidden screen waits for this:",
		"Ma session Claude ne prend pas tes demandes, son écran caché attend ceci :",
	)
	assistant.appear("sad", bubble=f"{said}\n\n{screen}")
	assistant.presence.stay(reading_ms(said + screen))
	assistant.say_aloud(said)


def tell_claude_code_broke(assistant: Assistant, version: str, broken: dict[str, str]) -> None:
	""" Claude Code updated, and what the app reads of some of its surfaces lacks the shape it expects. """
	surfaces = ", ".join(broken)
	LOG.warning("Claude Code %s broke: %s", version, broken)
	said = tr(
		f"Claude Code updated to {version} and I can no longer read: {surfaces}. The log says why.",
		f"Claude Code est passé en {version} et je ne sais plus lire : {surfaces}. Le journal dit pourquoi.",
	)
	assistant.appear("sad", bubble=said)
	assistant.presence.stay(reading_ms(said))
	assistant.say_aloud(said)
	assistant.turn.flush()


def tell_set_aside(assistant: Assistant, reason: str) -> None:
	""" A change to the app's code broke it, and was put aside in git. """
	said = tr(
		f"A change to my code broke me, so I put it aside in git: {reason}",
		f"Un changement de mon code me cassait, je l'ai mis de côté dans git : {reason}",
	)
	assistant.appear("sad", bubble=said)
	assistant.presence.stay(reading_ms(said))
	assistant.say_aloud(said)


def tell_module_problems(assistant: Assistant, problems: list[str]) -> None:
	""" Tells which modules were skipped, as `clairechan.modules` found them broken. """
	lines = "\n".join(f"- {problem}" for problem in problems)
	assistant.appear("sad", bubble=tr(f"I skipped some modules:\n{lines}", f"J'ai écarté des modules :\n{lines}"))


def tell_hub_outdated(assistant: Assistant) -> None:
	""" Says that the phone cannot reach her until whichever of the hub and the PC is behind is updated. """
	said = tr(
		"My hub and I speak other versions of our protocol, so my phone cannot reach me. "
		"Update the one that is behind: the hub or this PC.",
		"Mon hub et moi ne parlons pas la même version, mon téléphone ne peut plus me joindre. "
		"Mets à jour celui qui est en retard : le hub ou ce PC.",
	)
	assistant.appear("sad", bubble=said)
	assistant.presence.stay(reading_ms(said))
	assistant.say_aloud(said)


def say_goodbye(assistant: Assistant, compacting_s: int) -> None:
	""" The app quits once the conversation is compacted, within `compacting_s`, at once when it is 0: she shows it until then. """
	assistant.turn.quit()
	said = tr(
		f"Closing... I compact our conversation first, {compacting_s // 60} min at most.",
		f"Je me ferme... Je compacte d'abord notre conversation, {compacting_s // 60} min au plus.",
	) if compacting_s else tr("Closing... Bye!", "Je me ferme... À bientôt !")
	assistant.appear("hello", bubble=said)

