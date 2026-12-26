""" Claire reacting to what she hears and to what the turn of her Claude Code conversation tells, through its hook events. """
# Imports
import logging
import random
import threading
from collections.abc import Mapping

import stouputils as stp
from PySide6.QtCore import QObject, Signal
from PySide6.QtGui import QGuiApplication

from clairechan.config import FOLLOW_UP_S, TRANSCRIBING_S, Config
from clairechan.face import actions, avatar as avatar_module
from clairechan.face.actions import screen as screen_actions, session as session_actions
from clairechan.face.actions.report import Answer, Report
from clairechan.face.avatar.pill import Pill
from clairechan.face.permission.asker import Asker
from clairechan.face.presence import HEARD_MS, Presence, reading_ms
from clairechan.face.turn import Phase, Turn
from clairechan.i18n import tr
from clairechan.voice.engines.base import Vowels

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
FILLERS: tuple[tuple[str, str], ...] = (
	("I'm on it, I'll tell you when it's done.", "Je m'en occupe, je te préviens."),
	("Here we go, I'm looking into it.", "C'est parti, je regarde ça."),
	("Okay, I'm running it in the background.", "Ok, je lance ça en arrière-plan."),
)
""" What she says when she hands work to an agent: always these lines, so that their translation and sound are kept. """


# Classes
@stp.inheritable
class Assistant(QObject):
	""" What Claire shows at each step of a request, as her ears and the turn of her session tell it. """
	announced = Signal(object)
	""" Something to tell the user, from a thread that had to wait for it. """
	restart_app = Signal()
	""" She was told to start the whole app again. """
	free = Signal()
	""" Nothing runs any more and she has left: the moment to apply a change to the app's code. """
	speak = Signal(str, int)
	""" A line to say aloud, with the voice style of the config, emitted only while her voice is on. """
	hush = Signal()
	""" She is called while her voice may still be saying something. """

	def __init__(self, avatar: avatar_module.Avatar, pill: Pill, config: Config) -> None:
		super().__init__()
		self.config = config
		self.avatar = avatar
		self.avatar.bubble.typing_speed = config.typing_speed
		self.pill = pill
		self.heard = ("", "", "")
		""" The request she last showed as heard: as sent, what Whisper wrote of it when Haiku corrected it, and the line after. """
		self.showing_whisper = False
		self.quiet: set[str] = set()
		""" Settings changed from her menu and not reread yet, whose change she does not tell, the menu showing it already. """
		self.permissions = Asker(config, pointed=lambda: avatar.isVisible() and avatar.underMouse())
		self.presence = Presence(avatar, pill)
		self.turn = Turn(self.permissions, self.presence)

		self.permissions.asked.connect(self.on_asked)
		self.permissions.closed.connect(self.on_closed)
		self.permissions.opened.connect(self.presence.on_open_requests)
		self.presence.dismiss.timeout.connect(self.leave)
		self.turn.prompted.connect(self.on_prompted)
		self.turn.acting.connect(self.on_acting)
		self.turn.streamed.connect(self.on_streamed)
		self.turn.delegated.connect(self.on_delegated)
		self.turn.replied.connect(self.on_stop)
		self.turn.failed.connect(self.on_failure)
		self.turn.compacted.connect(self.leave)
		self.announced.connect(self.on_announce)

	def on_wake(self) -> None:
		self.hush.emit()
		avatar_module.chime("wake")
		self.appear("hello", bubble=tr("Yes?", "Oui ?"))
		self.presence.stay(round(FOLLOW_UP_S * 1000))

	def on_hold(self) -> None:
		""" She listens as long as the push to talk keys stay down, so she does not leave after the usual wait. """
		self.hush.emit()
		avatar_module.chime("wake")
		self.presence.listening = True
		self.appear("hello", bubble=tr("I'm listening...", "Je t'écoute..."))
		self.presence.dismiss.stop()

	def on_release(self) -> None:
		""" The push to talk keys went up: she stops listening at once, and leaves at the latest once Whisper had its time. """
		self.presence.listening = False
		self.appear("thinking", bubble=tr("One moment...", "Un instant..."))
		self.presence.stay(round(TRANSCRIBING_S * 1000) + HEARD_MS)

	def on_typing(self) -> None:
		""" The keys type what is said: she stops talking, and steps aside if their press had brought her before Ctrl joined. """
		self.hush.emit()
		if self.presence.listening:
			self.presence.listening = False
			self.leave()

	def on_dictation(self, text: str) -> None:
		english_hint, french_hint = self.config.done_hints
		self.appear("idle", bubble=tr(f'"{text}" Say "{english_hint}" to send.', f"« {text} » Dis « {french_hint} » pour envoyer."))
		self.presence.dismiss.stop()

	def on_cancel(self) -> None:
		LOG.info("Request cancelled")
		self.appear("idle", bubble=tr("Okay, forget it.", "D'accord, j'oublie."))
		self.presence.stay(HEARD_MS)

	@stp.overridable
	def on_command(self, text: str, misheard: str = "") -> None:
		""" Carries out or sends a request her ears heard, `misheard` being what Whisper wrote of it when Haiku corrected it. """
		LOG.info("Heard: %s", text)
		if routed := actions.route(text):
			action, arguments = routed
			LOG.info("Local action: %s", action.name)
			if action.threaded:
				self.announce(action, arguments)
				return
			said = self.run_action(action, arguments)
			self.appear("present", bubble=said)
			self.presence.stay(reading_ms(str(said)))
			return

		if self.on_unknown_command(text):
			return

		later = tr(" I'll pass it on right after.", " Je le transmets juste après.") if self.turn.held else ""
		self.heard = (text, misheard, later)
		self.show_heard(whisper=False)
		self.turn.queue(text)

	def show_heard(self, *, whisper: bool) -> None:
		""" Shows the request she last heard as it is sent and, when Haiku corrected it, a mark that a click on turns into what
		Whisper wrote beside it, and back. """
		text, misheard, later = self.heard
		self.showing_whisper = whisper
		sent = tr(f'"{text}"', f"« {text} »")
		if misheard and whisper:
			sent = tr(f'Whisper heard: "{misheard}"\n\nSent: {sent}', f"Whisper a entendu : « {misheard} »\n\nEnvoyé : {sent}")
		mark = f" [{tr('back', 'retour') if whisper else tr('corrected', 'corrigé')}]({avatar_module.HEARD_LINK})" if misheard else ""
		self.appear("idle", bubble=sent + mark + later)
		self.presence.stay(max(HEARD_MS, reading_ms(sent)))

	def on_heard_mark(self) -> None:
		self.show_heard(whisper=not self.showing_whisper)

	@stp.overridable
	def run_action(self, action: actions.Action, arguments: Mapping[str, str | None]) -> Answer:
		""" Carries the action out, whoever asked, and returns what it says about it. """
		text = action.run(arguments)
		match action.name:
			case "stop_all":
				self.turn.stop_all()
			case "restart_app":
				self.restart_app.emit()
			case "model" if model := session_actions.chosen_model(arguments):
				self.switch_model(model)
			case "move_to_screen" if (screen := screen_actions.SCREENS[(arguments.get("screen") or "1").lower()]) <= screen_count():
				self.avatar.move_to_screen(screen)
			case "compact":
				self.turn.queue("/compact")
			case _:
				pass
		return text

	def switch_model(self, model: str) -> None:
		self.turn.queue(f"/model {model}")

	def announce(self, action: actions.Action, arguments: Mapping[str, str | None]) -> None:
		""" Has her tell what the action says, carried out on a thread since the Qt one would freeze while it waits. """
		threading.Thread(target=lambda: self.announced.emit(action.run(arguments)), daemon=True).start()

	def on_announce(self, text: Answer) -> None:
		self.appear("present", bubble=text)
		self.presence.stay(reading_ms(str(text)))

	def on_asked(self, bubble: str, said: str) -> None:
		""" She asks a permission request, or the next of Claude's questions: the commands wait for the answer. """
		self.presence.dismiss.stop()
		self.appear("please", bubble)
		self.avatar.bubble.offer(self.permissions.choices(), self.permissions.options())
		if said:
			self.say_aloud(said)

	def on_closed(self, expression: str, bubble: str) -> None:
		self.appear(expression, bubble)
		self.presence.stay(HEARD_MS)

	def on_prompted(self, prompt: str) -> None:
		if not self.pill.isVisible():
			self.appear("thinking", bubble=prompt)

	def on_acting(self, activity: str) -> None:
		if self.pill.isVisible() or self.presence.covered(self.turn.agents):
			return
		# Recorded only once shown, so that the same activity shows when the pill gives way
		self.turn.activity = activity
		self.appear("working", bubble=activity)

	def on_streamed(self, message: str, streaming: bool) -> None:  # noqa: FBT001 # a Qt slot, which receives the signal's values by position
		if not self.pill.isVisible() and not self.presence.covered(self.turn.agents):
			self.appear("idle", bubble=message, talking=streaming)

	def on_delegated(self) -> None:
		self.say_aloud(tr(*random.choice(FILLERS)))

	@stp.overridable
	def on_stop(self, reply: str) -> None:
		LOG.info("Reply: %s", reply)
		self.turn.end()
		if not reply:
			self.presence.stay(HEARD_MS)
			self.turn.flush()
			return

		if not self.turn.agents:
			avatar_module.chime("done")
		self.appear("present" if self.turn.worked else "happy", bubble=reply)
		self.presence.stay(reading_ms(reply))
		spoken = self.turn.spoken if self.config.voice_language == "ja" and self.config.voice_engine not in ("windows", "sapi") else ""
		self.say_aloud(spoken or reply)
		self.turn.flush()
		self.after_reply(reply)

	def on_failure(self, error: str) -> None:
		LOG.warning("Request failed: %s", error)
		self.turn.end()
		self.appear("sad", bubble=tr(f"Oops, the request failed ({error}).", f"Oups, la requête a échoué ({error})."))
		self.presence.stay(reading_ms(error))
		self.turn.flush()
		if error == "rate_limit":
			self.announce(actions.find("plan_usage"), {})

	def say_aloud(self, text: str) -> None:
		if self.config.voice:
			self.speak.emit(text, self.config.voice_style)

	def on_speaking(self, vowels: Vowels) -> None:
		""" Keeps her up until her voice has said the line, if she was going to leave before. """
		self.permissions.on_speaking(vowels[-1][0])
		self.presence.extend(vowels[-1][0])

	def on_read(self) -> None:
		if self.presence.showing:
			self.leave()

	@property
	def asking(self) -> bool:
		""" Whether she asks a permission request aloud. """
		return self.permissions.pending is not None

	@stp.overridable
	def appear(self, expression: str, bubble: Answer, *, talking: bool = False) -> None:
		expression, bubble = self.before_appear(expression, bubble)
		self.pill.hide()
		self.avatar.scene = None
		self.avatar.set_expression(expression, talking=talking, bubble=bubble if isinstance(bubble, Report) else str(bubble))
		self.avatar.pop_in()

	@stp.hook
	def before_appear(self, expression: str, bubble: Answer) -> tuple[str, Answer]:
		""" Called as she is about to show `bubble` with `expression`, which it gives back, changed or not. """
		return expression, bubble

	@stp.hook
	def after_reply(self, reply: str) -> None:
		""" Called once she has shown and said the session's reply that ends a turn. """

	@stp.hook
	def on_unknown_command(self, text: str) -> bool:
		""" Called with a spoken request no action's phrase matches, before it goes to the session: True keeps it from it. """
		return False

	def leave(self) -> None:
		""" Out of the way once nothing needs her: the pill while work goes on or requests stay open, hidden otherwise, never while she
		listens or the app quits. A turn that only waits for answers to open requests lets the changed code be applied. """
		if self.presence.listening or self.turn.phase is Phase.QUITTING:
			return
		if self.turn.busy or self.turn.agents or self.permissions.open:
			self.presence.shrink()
			if self.permissions.open and not (self.asking or self.turn.agents):
				self.free.emit()
			return
		self.presence.away()
		self.turn.restart_if_wanted()
		self.free.emit()


# Functions
def screen_count() -> int:
	return len(QGuiApplication.screens())

