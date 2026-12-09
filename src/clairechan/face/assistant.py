""" Claire reacting to what she hears and to her Claude Code conversations, through their hook events. """
# Imports
import logging
import random
import threading
import time
from collections import deque
from collections.abc import Callable, Mapping
from concurrent.futures import Future
from functools import partial

import stouputils as stp
from PySide6.QtCore import QObject, QPoint, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from stouputils.typing import JsonDict

from clairechan.claude_code import REPORTS, hooks
from clairechan.config import FOLLOW_UP_S, TRANSCRIBING_S, Config
from clairechan.conversations.permission import QUESTION_TOOL, questions_of
from clairechan.face import actions, avatar as avatar_module, markdown, sounds
from clairechan.face.actions import screen as screen_actions, session as session_actions
from clairechan.face.actions.agents.service import describe_tool, log_usage
from clairechan.face.actions.report import Answer, Report
from clairechan.face.avatar.pill import Pill
from clairechan.face.permission.questions import Questionnaire
from clairechan.face.permission.view import bubble_markdown, question_markdown
from clairechan.i18n import tr
from clairechan.modules import skins
from clairechan.voice import mixer
from clairechan.voice.engines.base import Vowels

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
type Verdict = bool | dict[str, str]
""" The answer to a permission request: allowed or refused, or the answers to Claude's questions by their text, which allow it. """
LONG_TASK_MS: int = 20_000
""" How long a turn runs before she shrinks to the pill. """
HEARD_MS: int = 4000
""" How long the sentence she understood stays up when the session does not start on it right away. """
SPOKEN_MS: int = 1500
""" How long she stays once her voice has said a line. """
CONFIG_NOTICE_MS: int = 6000
""" How long she stays up to say what she applied from the saved config. """
COMPACT_IDLE_MS: int = 55 * 60_000
""" Quiet time after which a large session is compacted, while its prompt cache (1 h on a subscription) still makes that cheap. """
ANSWER_WINDOW_MS: int = 10_000
""" How long the user has to answer a permission request once her voice has said it, or once it shows when her voice is off,
in the headless mode: then it is refused for them. The remote control mode refuses it 60 s after it came. """
SPEECH_WAIT_MS: int = 20_000
""" How long her voice may take to start saying a permission request, translated first, before the user may answer it anyway. """
SESSION_KEYS: frozenset[str] = frozenset({"agent_model", "prompt", "commit_changes", "rtk", "name", "intro", "tone"})
""" Settings Claude Code reads only when it starts, applied by restarting the session on the same conversation. """
FILLERS: tuple[tuple[str, str], ...] = (
	("I'm on it, I'll tell you when it's done.", "Je m'en occupe, je te préviens."),
	("Here we go, I'm looking into it.", "C'est parti, je regarde ça."),
	("Okay, I'm running it in the background.", "Ok, je lance ça en arrière-plan."),
)
""" What she says when she hands work to an agent: always these lines, so that their translation and sound are kept. """
DIALOG_TOOLS: frozenset[str] = frozenset({"AskUserQuestion", "ExitPlanMode"})
""" Tools that ask the user on screen, where typed keys would pick an answer instead of reaching the prompt. """


# Classes
@stp.inheritable
class Assistant(QObject):
	""" What Claire shows at each step of a request, and when the next command may be typed into the session. """
	send = Signal(str, str)
	""" A command to send, which Claude Code takes at the next step of a running turn, held while a permission is asked,
	and who wrote it when the app did, empty for the user. """
	idle = Signal()
	""" No hook for `COMPACT_IDLE_MS` and no turn running. """
	listening_for_answer = Signal(bool)
	""" A permission request waits for a spoken answer, with whether it is Claude's questions, which any sentence may answer. """
	answer_settled = Signal()
	""" The permission request is answered, or has stopped waiting. """
	announced = Signal(object)
	""" Something to tell the user, from a thread that had to wait for it. """
	restart = Signal()
	""" The session starts again: `SESSION_KEYS` settings changed while she was free, or she was told to stop everything. """
	interrupt = Signal()
	""" She was told to stop everything while only the running turn of a headless session works: that turn alone stops. """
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
		self.commands: deque[tuple[str, str]] = deque()
		""" The commands waiting to be sent, each with who wrote it when the app did, empty for the user. """
		self.heard = ("", "", "")
		""" The request she last showed as heard: as sent, what Whisper wrote of it when Haiku corrected it, and the line after. """
		self.showing_whisper = False
		self.busy = False
		self.agents: set[str] = set()
		self.asking = False
		self.listening = False
		""" Whether the push to talk keys are down: she stays on screen until their release, whatever the session does meanwhile. """
		self.asked_tool: tuple[str, JsonDict] | None = None
		""" Name and input of the tool waiting for permission: only its completion answers the request, others run alongside. """
		self.compacting = False
		""" Whether a compaction the user asked for runs, which a command waits for. """
		self.terminal = False
		""" Whether the session types commands into a terminal, as the remote control mode does. """
		self.phone = False
		""" Whether the PC is a runner of the hub, whose phone may still answer a request she has stopped asking. """
		self.dialog: str | None = None
		""" The tool showing a question on that terminal until it completes (`DIALOG_TOOLS`), None when none does. """
		self.pending: Future[Verdict] | None = None
		self.questionnaire: Questionnaire | None = None
		""" Claude's questions she asks with the pending request, None when it waits for a yes or no. """
		self.answer_from = 0.0
		""" From when, in `time.monotonic` seconds, a spoken answer reaches the pending request: once her voice has said it. """
		self.answer_window = QTimer(self)
		self.answer_window.setSingleShot(True)
		self.answer_window.timeout.connect(self.on_unanswered)
		self.waiting: deque[tuple[str, JsonDict, str, Future[Verdict]]] = deque()
		""" The permission requests that came while she asked another one, asked in turn. """
		self.worked = False
		""" Whether the turn used a tool, which makes her present the result rather than smile. """
		self.own_turn = False
		""" Whether the running turn started from what the app typed: tool calls of the others stay off the bubble. """
		self.typed: list[str] = []
		""" What the app sent and whose turn has not started: prompts Claude Code makes itself stay off the bubble. """
		self.restart_pending = False
		self.quitting = False
		""" Whether the app is quitting: she keeps her goodbye up, whatever the session still does. """
		self.quiet: set[str] = set()
		""" Settings changed from her menu and not reread yet, whose change she does not tell, the menu showing it already. """
		self.activity = ""
		self.message_id = ""
		self.message = ""

		self.long_task = QTimer(self)
		self.long_task.setSingleShot(True)
		self.long_task.setInterval(LONG_TASK_MS)
		self.long_task.timeout.connect(self.shrink_unless_showing)
		self.dismiss = QTimer(self)
		self.dismiss.setSingleShot(True)
		self.dismiss.timeout.connect(self.leave)
		self.idle_timer = QTimer(self)
		self.idle_timer.setSingleShot(True)
		self.idle_timer.setInterval(COMPACT_IDLE_MS)
		self.idle_timer.timeout.connect(self.on_idle)
		self.announced.connect(self.on_announce)

	def on_wake(self) -> None:
		self.hush.emit()
		avatar_module.chime("wake")
		self.appear("hello", bubble=tr("Yes?", "Oui ?"))
		self.dismiss.start(round(FOLLOW_UP_S * 1000))

	def on_hold(self) -> None:
		""" She listens as long as the push to talk keys stay down, so she does not leave after the usual wait. """
		self.hush.emit()
		avatar_module.chime("wake")
		self.listening = True
		self.appear("hello", bubble=tr("I'm listening...", "Je t'écoute..."))
		self.dismiss.stop()

	def on_release(self) -> None:
		""" The push to talk keys went up: she stops listening at once, and leaves at the latest once Whisper had its time. """
		self.listening = False
		self.appear("thinking", bubble=tr("One moment...", "Un instant..."))
		self.dismiss.start(round(TRANSCRIBING_S * 1000) + HEARD_MS)

	def on_unheard(self) -> None:
		""" Whisper did not transcribe what the keys held in time, most often as another program saturates the GPU. """
		said = tr(
			"I couldn't transcribe that in time, the graphics card seems busy: say it again in a moment.",
			"Je n'ai pas pu transcrire à temps, la carte graphique a l'air occupée : redis-le-moi dans un instant.",
		)
		self.appear("sad", bubble=said)
		self.dismiss.start(reading_ms(said))

	def on_typing(self) -> None:
		""" The keys type what is said: she stops talking, and steps aside if their press had brought her before Ctrl joined. """
		self.hush.emit()
		if self.listening:
			self.listening = False
			self.leave()

	def on_dictation(self, text: str) -> None:
		english_hint, french_hint = self.config.done_hints
		self.appear("idle", bubble=tr(f'"{text}" Say "{english_hint}" to send.', f"« {text} » Dis « {french_hint} » pour envoyer."))
		self.dismiss.stop()

	def on_cancel(self) -> None:
		LOG.info("Request cancelled")
		self.appear("idle", bubble=tr("Okay, forget it.", "D'accord, j'oublie."))
		self.dismiss.start(HEARD_MS)

	def on_config(self, config: Config, changed: list[str]) -> None:
		LOG.info("Config changed: %s", ", ".join(changed))
		self.config = config
		self.avatar.bubble.typing_speed = config.typing_speed
		if "avatar_zoom" in changed or "text_zoom" in changed:
			self.avatar.set_zoom(config.avatar_zoom, config.text_zoom)
			self.pill.set_zoom(config.avatar_zoom)
		if "name" in changed:
			self.avatar.bubble.name = config.name
		if "skin" in changed:
			self.avatar.set_skin(config.skin)
		if not {"name", "skin"}.isdisjoint(changed):
			mixer.name_session(config.name, skins.icon_file(skins.load(config.skin)))
		if "sounds" in changed:
			sounds.use(config.sounds)
			avatar_module.chime("done")
		if "bubble_width" in changed or "bubble_height" in changed:
			self.avatar.set_bubble_size(config.bubble_width, config.bubble_height)

		if "fps" in changed:
			self.avatar.set_fps(config.fps)
			self.pill.set_fps(config.fps)

		if "model" in changed:
			self.switch_model(config.model)
		restarting = not SESSION_KEYS.isdisjoint(changed)
		self.restart_pending = self.restart_pending or restarting
		told = [name for name in changed if name not in self.quiet]
		self.quiet.difference_update(changed)
		later = tr(
			" I'll restart the Claude session to apply it once I have nothing running.",
			" Je relance la session Claude pour l'appliquer dès que je n'ai plus rien en cours.",
		) if self.restart_pending else ""
		if told:
			names = ", ".join(told)
			self.appear("happy", bubble=tr(f"I reread your config: {names}.", f"J'ai relu ta config : {names}.") + later)
		elif restarting:
			self.appear("happy", bubble=later.strip())
		else:
			return
		self.dismiss.start(CONFIG_NOTICE_MS)

	def on_module_problems(self, problems: list[str]) -> None:
		""" Tells which modules were skipped, as `clairechan.modules` found them broken. """
		lines = "\n".join(f"- {problem}" for problem in problems)
		self.appear("sad", bubble=tr(f"I skipped some modules:\n{lines}", f"J'ai écarté des modules :\n{lines}"))

	def on_config_error(self, error: str) -> None:
		LOG.warning("Config not applied: %s", error)
		self.appear("sad", bubble=tr(
			f"I can't read your config, I'm keeping the settings I have: {error}",
			f"Je n'arrive pas à lire ta config, je garde les réglages que j'ai : {error}",
		))
		self.dismiss.start(CONFIG_NOTICE_MS)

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
			self.dismiss.start(reading_ms(str(said)))
			return

		if self.on_unknown_command(text):
			return

		later = tr(" I'll pass it on right after.", " Je le transmets juste après.") if self.held else ""
		self.heard = (text, misheard, later)
		self.show_heard(whisper=False)
		self.commands.append((text, ""))
		self.flush()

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
		self.dismiss.start(max(HEARD_MS, reading_ms(sent)))

	def on_heard_mark(self) -> None:
		self.show_heard(whisper=not self.showing_whisper)

	@stp.overridable
	def run_action(self, action: actions.Action, arguments: Mapping[str, str | None]) -> Answer:
		""" Carries the action out, whoever asked, and returns what it says about it. """
		text = action.run(arguments)
		match action.name:
			case "stop_all":
				self.stop_all()
			case "restart_app":
				self.restart_app.emit()
			case "model" if model := session_actions.chosen_model(arguments):
				self.switch_model(model)
			case "move_to_screen" if (screen := screen_actions.SCREENS[(arguments.get("screen") or "1").lower()]) <= screen_count():
				self.avatar.move_to_screen(screen)
			case "compact":
				self.commands.append(("/compact", ""))
				self.flush()
			case _:
				pass
		return text

	def switch_model(self, model: str) -> None:
		self.commands.append((f"/model {model}", ""))
		self.flush()

	def announce(self, action: actions.Action, arguments: Mapping[str, str | None]) -> None:
		""" Has her tell what the action says, carried out on a thread since the Qt one would freeze while it waits. """
		threading.Thread(target=lambda: self.announced.emit(action.run(arguments)), daemon=True).start()

	def on_announce(self, text: Answer) -> None:
		self.appear("present", bubble=text)
		self.dismiss.start(reading_ms(str(text)))

	def on_child_finished(self, name: str, child_id: str) -> None:
		LOG.info("Child session finished: %s", name)
		self.commands.append((tr(
			f"The sister session {name} ({child_id}) has finished its turn: "
			f"read its rapport.md and sum it up for me as {REPORTS} says.",
			f"La session sœur {name} ({child_id}) a fini son tour : "
			f"lis son rapport.md et résume-le-moi comme le dit {REPORTS}.",
		), "child"))
		self.flush()

	def on_alarm(self, label: str) -> None:
		avatar_module.chime("done")
		done = tr(f"Your timer is done: {label}.", f"Ton minuteur est terminé : {label}.")
		self.appear("present", bubble=done if label else tr("Your timer is done.", "Ton minuteur est terminé."))
		self.dismiss.start(HEARD_MS)

	def on_tool_call(self, action: actions.Action, arguments: dict[str, str], answer: Future[Answer]) -> None:
		""" The session called the action as a tool: she does it without interrupting what she shows. """
		LOG.info("Tool called: %s", action.name)
		if action.threaded:
			threading.Thread(target=self.settle, args=(action.run, arguments, answer), daemon=True).start()
		else:
			self.settle(partial(self.run_action, action), arguments, answer)

	def settle(self, run: Callable[[Mapping[str, str | None]], Answer], arguments: dict[str, str], answer: Future[Answer]) -> None:
		""" Sets on the future what the action answers, or what it raised, for the session to read either. """
		try:
			answer.set_result(run(arguments))
		except Exception as error:
			answer.set_exception(error)

	def stop_all(self) -> None:
		""" Drops the queued commands and what the session runs: a headless session without agents stops its turn and goes on,
		another starts again, which ends its agents too. """
		self.commands.clear()
		interrupt = not self.terminal and not self.agents
		self.agents.clear()
		self.end_turn()
		if interrupt:
			self.interrupt.emit()
			return
		self.restart_pending = False
		self.restart.emit()

	def on_hook(self, event: hooks.Event) -> None:
		if self.quitting:
			return
		self.idle_timer.start()
		match event:
			case hooks.UserPromptSubmit(prompt=prompt):
				self.on_prompt(prompt)
			case hooks.PreToolUse(tool_name=tool, tool_input=tool_input):
				if self.terminal and tool in DIALOG_TOOLS:
					self.dialog = tool
				self.on_tool(describe_tool(tool, tool_input))
			case hooks.PostToolUse(tool_name=tool) if tool == self.dialog:
				self.dialog = None
				self.flush()
			case hooks.PostToolUse(tool_name=tool, tool_input=tool_input) if self.asking and (tool, tool_input) == self.asked_tool:
				self.settle_permission()
				self.appear("thanks", bubble=tr("Thanks!", "Merci !"))
			case hooks.MessageDisplay(message_id=message_id, delta=delta, final=final):
				self.on_text(message_id, delta, streaming=not final)
			case hooks.SubagentStart(agent_id=agent):
				if not self.agents:
					self.say_aloud(tr(*random.choice(FILLERS)))
				self.agents.add(agent)
				self.shrink_unless_showing()
			case hooks.SubagentStop(agent_id=agent, transcript_path=transcript):
				self.agents.discard(agent)
				threading.Thread(target=log_usage, args=(transcript, agent), daemon=True).start()
			case hooks.Stop(last_assistant_message=text):
				self.on_stop(text or "")
			case hooks.StopFailure(error=error):
				self.on_failure(error)
			# Claude Code compacts on its own during a turn, which stays busy
			case hooks.PreCompact(trigger=trigger) if trigger != "auto":
				self.busy = True
				self.compacting = True
			case hooks.PostCompact(trigger=trigger) if trigger != "auto":
				self.end_turn()
				self.flush()
				self.leave()
			case hooks.ToolEvent() | hooks.PostToolUseFailure() | hooks.PreCompact() | hooks.PostCompact():
				pass

	def on_prompt(self, prompt: str) -> None:
		""" A turn starts, sent by the app, or started by Claude Code itself. """
		LOG.info("Prompt: %s", prompt)
		self.busy = True
		self.worked = False
		self.activity = ""
		self.dismiss.stop()
		self.long_task.start()
		self.own_turn = prompt in self.typed
		if self.own_turn:
			self.typed.remove(prompt)
			if not self.pill.isVisible():
				self.appear("thinking", bubble=prompt)

	def on_tool(self, activity: str) -> None:
		LOG.info("Action: %s", activity)
		self.worked = True
		if not self.own_turn:
			return
		if activity != self.activity and not self.asking and not self.pill.isVisible() and not self.showing_while_agents_run():
			self.activity = activity
			self.appear("working", bubble=activity)

	def on_permission(self, request: str, detail: str) -> None:
		""" Asks the user's yes or no to `request`, a few words for the log, her bubble showing `detail` in Markdown. """
		if self.asking:
			return
		LOG.info("Permission asked: %s", request)
		self.asking = True
		self.long_task.stop()
		opens = self.terminal and self.config.click == "conversations"
		click = tr(", or click on me", ", ou clique sur moi") if opens else ""
		self.appear("please", bubble=f"{detail}\n\n{tr(f'Say yes or no{click}.', f'Dis oui ou non{click}.')}")
		# The same words each time, so their translation and sound are kept rather than made again
		self.say_aloud(tr("I need your OK: say yes or no.", "J'ai besoin de ton accord : dis oui ou non."))

	def on_permission_request(self, tool: str, tool_input: JsonDict, title: str, answer: Future[Verdict]) -> None:
		""" A tool call waits for the user's yes or no, or Claude's questions for their answers, in the conversation her voice
		talks to or in `title`. """
		if self.asking:
			self.waiting.append((tool, tool_input, title, answer))
			return
		self.asked_tool = (tool, tool_input)
		self.dismiss.stop()
		questions = questions_of(tool_input) if tool == QUESTION_TOOL else []
		self.questionnaire = Questionnaire(questions) if questions else None
		if questions:
			self.ask_question(tr(f"In {title}:", f"Dans {title} :") if title else "")
		else:
			intro = tr(f"I need your OK, in {title}:", f"J'ai besoin de ton accord, dans {title} :") if title else tr(
				"I need your OK:", "J'ai besoin de ton accord :",
			)
			self.on_permission(describe_tool(tool, tool_input), f"{intro}\n\n{bubble_markdown(tool, tool_input)}")
		self.pending = answer
		self.wait_for_answer()
		self.listening_for_answer.emit(bool(questions))

	def ask_question(self, intro: str) -> None:
		""" Shows the question of `questionnaire` the user has not answered yet, under `intro`, and says that she asks one. """
		assert self.questionnaire
		place, count = len(self.questionnaire.answers) + 1, len(self.questionnaire.questions)
		LOG.info("Question %s of %s asked", place, count)
		self.asking = True
		self.long_task.stop()
		shown = question_markdown(self.questionnaire.current, place, count)
		self.appear("please", bubble=f"{intro}\n\n{shown}" if intro else shown)
		if place == 1:
			self.say_aloud(tr("I have a question: say an option, other, or no.", "J'ai une question : dis une option, autre, ou non."))
		else:
			self.say_aloud(tr("Next question.", "Question suivante."))

	def on_reply(self, text: str) -> None:
		""" A sentence said while she asks Claude's questions: the answer to the one shown, a refusal to talk them over, or
		neither, which she lets pass. """
		asked = self.questionnaire
		if not (self.pending and asked) or time.monotonic() < self.answer_from:
			return
		if asked.chats(text) or (not asked.dictating and self.config.deny.fullmatch(text)):
			self.on_verdict(allowed=False)
		elif not asked.hear(text):
			LOG.info("Heard no answer to her question")
		elif asked.dictating:
			self.appear("please", bubble=tr("I'm listening: say your answer.", "Je t'écoute : dis ta réponse."))
			self.say_aloud(tr("I'm listening.", "Je t'écoute."))
			self.wait_for_answer()
		elif not asked.done:
			self.ask_question("")
			self.wait_for_answer()
		else:
			self.on_verdict(asked.answers)

	def wait_for_answer(self) -> None:
		""" In the headless mode, the answer counts only within `ANSWER_WINDOW_MS` of the end of her voice saying the request,
		or of its showing when her voice is off, so that a word said before, or long after, never answers it. """
		if self.terminal:
			self.answer_from = 0.0
			return
		delay_ms = SPEECH_WAIT_MS if self.config.speaks else 0
		self.answer_from = time.monotonic() + delay_ms / 1000
		self.answer_window.start(delay_ms + ANSWER_WINDOW_MS)

	def on_unanswered(self) -> None:
		""" The user did not answer within `ANSWER_WINDOW_MS`: the request is refused for them, unless the PC is a runner of the hub,
		where it waits for the phone while her voice takes no answer. """
		if not self.pending:
			return
		LOG.info("Permission unanswered within %s ms", ANSWER_WINDOW_MS)
		if self.phone:
			bubble = tr("No answer here: it waits for your phone.", "Pas de réponse ici : ça attend ton téléphone.")
		else:
			bubble = tr("No answer, so I refused it.", "Pas de réponse, alors j'ai refusé.")
		self.appear("idle", bubble=bubble)
		self.dismiss.start(HEARD_MS)
		self.settle_permission()

	def on_permission_expired(self, answer: Future[Verdict], *, left_open: bool) -> None:
		""" A permission request stops taking a spoken answer: refused for the user, or left open in Claude Code's dialog,
		which takes the keys until it is answered on another device. """
		LOG.info("Permission unanswered")
		if left_open and answer is self.pending and self.asked_tool:
			self.dialog = self.asked_tool[0]
		if left_open:
			bubble = tr(
				"No answer: answer it in the session or on your phone.",
				"Pas de réponse : réponds dans la session ou sur ton téléphone.",
			)
		else:
			bubble = tr("No answer, so I refused it.", "Pas de réponse, alors j'ai refusé.")
		self.stop_asking(answer, bubble)

	def on_background(self, title: str, reply: str, *, failed: bool) -> None:
		""" Another conversation than the one her voice talks to ended its turn: she tells it, unless she waits for an answer. """
		LOG.info("Conversation %s ended its turn: %s", title, reply)
		if self.asking:
			return
		avatar_module.chime("done")
		self.appear("sad" if failed else "present", bubble=f"{title}\n{reply}")
		self.dismiss.start(reading_ms(reply))
		self.say_aloud(tr(f"{title} is done.", f"{title} : c'est fini."))

	def on_focus(self, *, busy: bool) -> None:
		""" Her voice talks to another conversation, which runs a turn or not: what was waiting for the last one is dropped. """
		self.commands.clear()
		self.typed.clear()
		self.agents.clear()
		self.busy = busy
		if busy:
			self.long_task.start()

	def on_account_switched(self, account: str) -> None:
		said = tr(
			f"This account reached its limits: I'm going on with the account {account}.",
			f"Ce compte a atteint ses limites : je continue avec le compte {account}.",
		)
		self.appear("present", bubble=said)
		self.dismiss.start(reading_ms(said))

	def on_verdict(self, allowed: Verdict) -> None:
		""" The user said yes or no to the pending permission request, or answered all of Claude's questions. """
		if not self.pending:
			return
		if time.monotonic() < self.answer_from:
			LOG.info("Answer ignored, heard before she finished asking: %s", "allowed" if allowed else "refused")
			return
		LOG.info("Permission answered: %s", "allowed" if allowed else "refused")
		self.pending.set_result(allowed)
		self.pending = None
		if allowed:
			self.appear("thanks", bubble=tr("Thanks!", "Merci !"))
		elif self.questionnaire:
			self.appear("idle", bubble=tr("All right, let's talk it over.", "D'accord, on en discute."))
		else:
			self.appear("idle", bubble=tr("Got it, I'll leave it alone.", "Compris, je n'y touche pas."))
		self.dismiss.start(HEARD_MS)
		self.settle_permission()

	def on_answered_elsewhere(self, answer: Future[Verdict]) -> None:
		""" A permission request was answered on another device, such as the phone: she stops asking it, or will not ask it. """
		self.stop_asking(answer, tr("Answered from your phone.", "Répondu depuis ton téléphone."))

	def stop_asking(self, answer: Future[Verdict], bubble: str) -> None:
		""" Drops a permission request settled without her: from the queue, or from her face with a bubble that says why. """
		if answer is not self.pending:
			self.waiting = deque(waiting for waiting in self.waiting if waiting[3] is not answer)
			answer.cancel()
			return
		self.appear("idle", bubble=bubble)
		self.dismiss.start(HEARD_MS)
		self.settle_permission()

	def settle_permission(self) -> None:
		""" Closes a pending permission prompt, allowed or not, and restarts the countdown to the pill. """
		self.answer_window.stop()
		self.questionnaire = None
		if self.pending:
			self.pending.cancel()
			self.pending = None
		if self.asking:
			self.asking = False
			self.long_task.start()
			self.answer_settled.emit()
		if self.waiting:
			self.on_permission_request(*self.waiting.popleft())
		self.flush()

	def on_text(self, message_id: str, delta: str, *, streaming: bool) -> None:
		self.message = self.message + delta if message_id == self.message_id else delta
		self.message_id = message_id
		if not self.pill.isVisible() and not self.showing_while_agents_run():
			self.appear("idle", bubble=self.message, talking=streaming)

	@stp.overridable
	def on_stop(self, reply: str) -> None:
		LOG.info("Reply: %s", reply)
		self.end_turn()
		if not self.agents:
			avatar_module.chime("done")
		self.appear("present" if self.worked else "happy", bubble=reply)
		self.dismiss.start(reading_ms(reply))
		self.say_aloud(reply)
		self.flush()
		self.after_reply(reply)

	def on_stopped(self) -> None:
		""" The turn was stopped from another device: she shows it ended, and sends what waited. """
		self.end_turn()
		self.appear("present", bubble=tr("Stopped.", "Arrêtée."))
		self.dismiss.start(HEARD_MS)
		self.flush()

	def on_failure(self, error: str) -> None:
		LOG.warning("Request failed: %s", error)
		self.end_turn()
		self.appear("sad", bubble=tr(f"Oops, the request failed ({error}).", f"Oups, la requête a échoué ({error})."))
		self.dismiss.start(reading_ms(error))
		self.flush()
		if error == "rate_limit":
			self.announce(actions.find("plan_usage"), {})

	def on_session_lost(self) -> None:
		""" Claude Code stopped by itself and was started again: what it was running is gone. """
		self.agents.clear()
		self.on_failure(tr("my Claude session stopped, I started it again", "ma session Claude s'est arrêtée, je l'ai relancée"))

	def on_session_stuck(self, screen: str) -> None:
		""" The hidden session took no prompt, held by what its screen shows, a dialog the user never sees. """
		LOG.warning("The session is stuck on:\n%s", screen)
		said = tr(
			"My Claude session is not taking your requests, its hidden screen waits for this:",
			"Ma session Claude ne prend pas tes demandes, son écran caché attend ceci :",
		)
		self.appear("sad", bubble=f"{said}\n\n{screen}")
		self.dismiss.start(reading_ms(said + screen))
		self.say_aloud(said)

	def on_claude_code_broke(self, version: str, broken: dict[str, str]) -> None:
		""" Claude Code updated, and what the app reads of some of its surfaces lacks the shape it expects. """
		surfaces = ", ".join(broken)
		LOG.warning("Claude Code %s broke: %s", version, broken)
		said = tr(
			f"Claude Code updated to {version} and I can no longer read: {surfaces}. The log says why.",
			f"Claude Code est passé en {version} et je ne sais plus lire : {surfaces}. Le journal dit pourquoi.",
		)
		self.appear("sad", bubble=said)
		self.dismiss.start(reading_ms(said))
		self.say_aloud(said)
		self.flush()

	def on_set_aside(self, reason: str) -> None:
		""" A change to the app's code broke it, and was put aside in git. """
		said = tr(
			f"A change to my code broke me, so I put it aside in git: {reason}",
			f"Un changement de mon code me cassait, je l'ai mis de côté dans git : {reason}",
		)
		self.appear("sad", bubble=said)
		self.dismiss.start(reading_ms(said))
		self.say_aloud(said)

	def on_quitting(self, compacting_s: int) -> None:
		""" The app quits once the conversation is compacted, within `compacting_s`, at once when it is 0: she shows it until then. """
		self.quitting = True
		self.dismiss.stop()
		said = tr(
			f"Closing... I compact our conversation first, {compacting_s // 60} min at most.",
			f"Je me ferme... Je compacte d'abord notre conversation, {compacting_s // 60} min au plus.",
		) if compacting_s else tr("Closing... Bye!", "Je me ferme... À bientôt !")
		self.appear("hello", bubble=said)

	def say_aloud(self, text: str) -> None:
		if self.config.voice:
			self.speak.emit(text, self.config.voice_style)

	def on_speaking(self, vowels: Vowels) -> None:
		""" Keeps her up until her voice has said the line, if she was going to leave before. While she asks a permission
		in the headless mode, the time to answer it starts once she has said it. """
		if self.pending and not self.terminal:
			spoken_ms = round(1000 * vowels[-1][0])
			self.answer_from = time.monotonic() + spoken_ms / 1000
			self.answer_window.start(spoken_ms + ANSWER_WINDOW_MS)
		if self.dismiss.isActive():
			self.dismiss.start(max(self.dismiss.remainingTime(), round(1000 * vowels[-1][0]) + SPOKEN_MS))

	def on_read(self) -> None:
		if self.dismiss.isActive():
			self.leave()

	def end_turn(self) -> None:
		self.busy = False
		self.asking = False
		self.dialog = None
		self.compacting = False
		self.long_task.stop()

	@property
	def held(self) -> bool:
		""" Whether a command waits: a permission is asked, a dialog takes the keys, or a compaction the user asked for runs. """
		return self.asking or self.dialog is not None or self.compacting

	def flush(self) -> None:
		""" Sends the waiting commands, even during a turn: Claude Code takes each at its next step, within the turn. """
		while self.commands and not self.held:
			command, origin = self.commands.popleft()
			self.typed.append(command)
			# Joined to the running turn, the command gets its answer there, so the turn reaches the bubble from now on
			self.own_turn = self.own_turn or self.busy
			self.send.emit(command, origin)

	@stp.overridable
	def appear(self, expression: str, bubble: Answer, *, talking: bool = False) -> None:
		expression, bubble = self.before_appear(expression, bubble)
		self.pill.hide()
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

	def showing_while_agents_run(self) -> bool:
		""" Whether the bubble holds something she was asked for, which the tool calls and texts of the agents must not replace. """
		return bool(self.agents) and self.dismiss.isActive()

	def shrink_unless_showing(self) -> None:
		""" Gives way to the pill, but not while the bubble holds something she was asked for, or while she listens. """
		if not self.dismiss.isActive() and not self.listening:
			self.shrink()

	def shrink(self) -> None:
		self.avatar.pop_out()
		self.pill.show_at(self.avatar.home() + QPoint(self.avatar.width(), self.avatar.height()))

	def leave(self) -> None:
		""" Out of the way once nothing needs her: the pill while work goes on, hidden otherwise, never while she listens. """
		if self.listening:
			return
		if self.busy or self.agents:
			self.shrink()
			return
		self.pill.hide()
		self.avatar.pop_out()
		if self.restart_pending:
			self.restart_pending = False
			self.restart.emit()
		self.free.emit()

	def on_idle(self) -> None:
		if not self.busy:
			self.idle.emit()


# Functions
def screen_count() -> int:
	return len(QGuiApplication.screens())


def reading_ms(text: str) -> int:
	""" How long a text stays up: 4 s, plus 50 ms per character, which the bubble scrolls through at that pace, 60 s at most. """
	return min(4000 + 50 * len(markdown.plain(text)), 60_000)

