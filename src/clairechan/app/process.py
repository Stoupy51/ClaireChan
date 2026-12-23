""" The process of the app, `python -m clairechan.app`: it builds her ears, her voice, her sessions and her link to the hub,
starts her face beside them, and connects what each of them reports to the others.
"""
# Imports
import faulthandler
import logging
import os
import signal
import sys
import threading
from collections.abc import Callable
from datetime import datetime
from functools import partial
from logging.handlers import RotatingFileHandler

import stouputils as stp
from PySide6.QtCore import QCoreApplication, QFileSystemWatcher, QTimer
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from stouputils.typing import JsonDict

from clairechan import garbage, i18n, parts
from clairechan.app import INSTANCE_NAME, hub_service, loop
from clairechan.app.core import Core
from clairechan.app.face_process import Face
from clairechan.app.hub_link import link
from clairechan.app.hub_link.remote_tools import RemoteTools
from clairechan.app.quitting import COMPACT_TIMEOUT_MS, shut_down
from clairechan.app.sessions.hook_server import HookServer
from clairechan.app.sessions.mcp_server import ActionServer
from clairechan.app.sessions.session import Session, forget_files
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import panels, probes, updates
from clairechan.config import USER_CONFIG, Config
from clairechan.conversations.copies import Rules
from clairechan.conversations.registry import name
from clairechan.engines.codex_process import account_list
from clairechan.hub_protocol.settings import HubSettings, read_token
from clairechan.i18n import tr
from clairechan.launcher import READY
from clairechan.link import PEER, to_face
from clairechan.modules import skins
from clairechan.paths import APP_DATA, CRASH_FILE, LOG_FILE
from clairechan.runner import wsl
from clairechan.voice import mixer, push_to_talk
from clairechan.voice.audio import GPU, microphone
from clairechan.voice.correction import Corrector
from clairechan.voice.engines.base import Vowels
from clairechan.voice.listener import Listener
from clairechan.voice.meeting import MEETING
from clairechan.voice.speech import Voice

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
LOG_BYTES: int = 5_000_000
LOG_BACKUPS: int = 20
""" The log is cut every `LOG_BYTES`, and these many older files are kept besides the current one (about 100 MB, weeks of use). """
CRASH_MARKER: str = "=== start "
""" Written to the crash file at each start, so that what follows the last one is what the last run left. """
STARTUP_S: float = 60.0
""" How long the session, Whisper and her face may take to start before the app reports them as failed. """
ASK_FIRST_S: float = 4.0
""" How long a tool call waits for her face to say whether the user must be asked first, within the 5 s its hook has. """
SAVED_MS: int = 300
""" Quiet time after the config file changed before it is read, as editors write it in several steps. """


# Functions
def tell_cue(cue: type[to_face.Cue]) -> None:
	""" Tells her face what her ears heard when it holds no words, with the language of what was said, which her own lines follow. """
	PEER.send(cue(language=i18n.heard))


def tell_dictated(text: str) -> None:
	PEER.send(to_face.Dictated(value=text, language=i18n.heard))


def tell_heard(corrector: Corrector, request: str) -> None:
	""" Tells her face a request her ears heard, with what Whisper wrote of it when Haiku corrected it, empty otherwise. """
	PEER.send(to_face.Heard(value=request, misheard=corrector.heard_as(request), language=i18n.heard))


def tell_answered(allowed: bool) -> None:  # noqa: FBT001 # a Qt slot, which receives the signal's value by position
	PEER.send(to_face.Answered(value=allowed, language=i18n.heard))


def tell_replied(text: str) -> None:
	PEER.send(to_face.Replied(value=text, language=i18n.heard))


def tell_ears_broken(problems: list[str]) -> None:
	PEER.send(to_face.EarsBroken(value=problems, language=i18n.heard))


def tell_speaking(vowels: Vowels) -> None:
	PEER.send(to_face.Speaking(vowels=vowels))


def ask_first(tool: str, tool_input: JsonDict) -> str | None:
	""" Why the session must ask the user before one of her tools acts, which her face knows, None when it need not. """
	if not tool.startswith("mcp__clairechan__"):
		return None
	try:
		return PEER.ask(to_face.Reason(tool=tool, input=tool_input)).result(ASK_FIRST_S).reason
	except (TimeoutError, ConnectionError):
		return tr(
			"Her face does not answer, so nothing says whether this tool is safe to use.",
			"Son visage ne répond pas, rien ne dit si cet outil est sûr.",
		)


def engine(*, remote_control: bool) -> type[Session]:
	""" The engine of her sessions: the remote control mode loads its terminal only when the config chooses it. """
	if not remote_control:
		return parts.part("stream_session", StreamSession)
	from clairechan.app.sessions.remote.session import RemoteSession

	return parts.part("remote_session", RemoteSession)


def report_ready(session: Session, listener: Listener, face: Face) -> None:
	""" Tells `main`, through stdout, how the session and Whisper started, once her face is there. """
	if not face.ready.wait(STARTUP_S):
		return
	agent = "Codex" if session.account.engine == "codex" else "Claude Code"
	if session.started.wait(STARTUP_S):
		stp.info(f"{agent} runs the conversation: {stp.CYAN}{name(session.conversation)}")
		if session.link:
			stp.info(f"Remote Control: {stp.CYAN}{session.link}")
		if session.account.engine == "claude":
			stp.info(f"Plan usage: {panels.plan_usage()}")
	else:
		stp.warning(f"{agent} did not start: run uv run clairechan-setup, then start the app again", file=sys.stdout)
	if listener.loaded.wait(STARTUP_S):
		stp.info("Whisper runs on the GPU" if GPU else "Whisper runs on the CPU, after the wake phrase only")
	else:
		stp.warning("Whisper did not load", file=sys.stdout)
	stp.info(f"Log: {stp.CYAN}{LOG_FILE}")
	print(READY, end="", flush=True)


def follow_claude_code(face: Face, tell_models: Callable[[], object]) -> None:
	""" Keeps Claude Code up to date once her face is up, which hears what a new version broke. """
	if face.ready.wait(STARTUP_S):
		updates.follow(tell_models, report_broken)


def report_broken() -> None:
	""" Tells her face what broke on a version of Claude Code the probes did not check yet. """
	if (update := probes.after_update()) and update.broken:
		PEER.send(to_face.ClaudeCodeBroke(version=update.version, broken=update.broken))


def replace_running_app() -> None:
	""" Has the app already running quit, and waits until it has, so that starting the app again applies new code and settings. """
	running = QLocalSocket()
	running.connectToServer(INSTANCE_NAME)
	if running.waitForConnected(1000):
		running.waitForDisconnected(COMPACT_TIMEOUT_MS + 10_000)


def report_previous_crash() -> None:
	""" Writes in the log what the last run left in the crash file, so that a crash shows next to the lines before it. """
	if not CRASH_FILE.exists():
		return
	_, marker, last_run = CRASH_FILE.read_text(encoding="utf-8").rpartition(CRASH_MARKER)
	if marker and (crash := last_run.partition("\n")[2].strip()):
		LOG.critical("The previous run crashed:\n%s", crash)


def run() -> None:
	APP_DATA.mkdir(parents=True, exist_ok=True)
	logging.basicConfig(
		handlers=[RotatingFileHandler(LOG_FILE, maxBytes=LOG_BYTES, backupCount=LOG_BACKUPS, encoding="utf-8")],
		level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s",
	)
	LOG.setLevel(logging.INFO)
	# Without a console the default hooks print tracebacks nowhere
	sys.excepthook = lambda _kind, exception, _trace: logging.critical("Uncaught error", exc_info=exception)
	# A crash in native code, which no Python hook sees, dumps the stack of every thread here
	report_previous_crash()
	crash_log = CRASH_FILE.open("a", encoding="utf-8")
	crash_log.write(f"{CRASH_MARKER}{datetime.now():%Y-%m-%d %H:%M:%S} ===\n")
	crash_log.flush()
	faulthandler.enable(crash_log)
	threading.excepthook = lambda hook: logging.critical("Uncaught error in %s", hook.thread, exc_info=hook.exc_value)
	# Qt's event loop never hands control back to Python's KeyboardInterrupt, so let Ctrl+C end the process directly
	signal.signal(signal.SIGINT, signal.SIG_DFL)

	app = QCoreApplication(sys.argv)
	garbage.collect_on_qt_thread()
	# Her headless sessions' engines and the hub link run on it, to the end at quit
	loop.loop()
	replace_running_app()
	instance = QLocalServer()
	instance.listen(INSTANCE_NAME)
	config, config_error = Config.start()
	if config_error:
		LOG.warning("Config not read, the defaults are used: %s", config_error)
	mixer.name_session(config.name, skins.icon_file(skins.load(config.skin)))
	parts.ORDER[:] = config.modules
	forget_files()

	face = Face()
	sessions = engine(remote_control=config.remote_control)
	hooks = parts.part("hook_server", HookServer)(ask_first, sessions)
	tools = parts.part("action_server", ActionServer)(PEER)
	listener = parts.part("listener", Listener)(config)
	style = config.voice_style if config.speaks else None
	voice = parts.part("voice", Voice)(
		style, config.volume, listener.wait_for_user, config.voice_engine, config.voice_language, config.name,
	)

	settings = HubSettings.load()
	rules = Rules(settings.own_remotes, settings.never_copied, settings.private_tools)
	hub = parts.part("hub_link", link.HubLink)(token, settings.runners, rules) if settings.url and (token := read_token()) else None
	if hub:
		hub.remote_tools = RemoteTools(tools, ask_first, rules, hub.send)
		hub.listener = listener
	core = parts.part("core", Core)(face, hooks, tools, listener, voice, hub, sessions)

	instance.newConnection.connect(partial(shut_down, core))
	face.gave_up.connect(partial(app.exit, 1))
	voice.started.connect(tell_speaking)
	for heard, cue in (
		(listener.woke, to_face.Woke), (listener.cancelled, to_face.Cancelled), (listener.held, to_face.Held),
		(listener.released, to_face.Released), (listener.unheard, to_face.Unheard), (listener.typing, to_face.Typing),
	):
		heard.connect(partial(tell_cue, cue))
	listener.dictated.connect(tell_dictated)
	listener.heard.connect(partial(tell_heard, listener.corrector))
	listener.answered.connect(tell_answered)
	listener.replied.connect(tell_replied)
	listener.ears_broken.connect(tell_ears_broken)
	for close in (core.close, voice.end, face.close, MEETING.close, listener.corrector.close):
		app.aboutToQuit.connect(close)

	watcher = QFileSystemWatcher([str(USER_CONFIG)])
	saved = QTimer(singleShot=True, interval=SAVED_MS)
	saved.timeout.connect(partial(core.reload_config, watcher))
	watcher.fileChanged.connect(saved.start)
	threading.Thread(target=listener.run, args=(microphone(),), daemon=True).start()
	threading.Thread(
		target=push_to_talk.watch,
		args=(lambda: listener.config.push_to_talk, listener.holding, listener.ctrl_held, listener.press), daemon=True,
	).start()
	# Its waits for the session and Whisper would otherwise freeze the app until they are done
	threading.Thread(target=report_ready, args=(core.focused(), listener, face), daemon=True).start()
	# A transcription the last run left unstopped, once Whisper is loaded so it is not loaded twice
	threading.Thread(target=MEETING.resume, args=(listener.loaded,), daemon=True).start()
	tell_models = (lambda: hub.send(account_list(core.pool))) if hub else lambda: None
	threading.Thread(target=follow_claude_code, args=(face, tell_models), daemon=True).start()

	if settings.listen:
		hub_service.HubService(app, settings.tls)
	if hub:
		hub.start()
	if hub and settings.wsl:
		runner = wsl.start()
		app.aboutToQuit.connect(partial(wsl.stop, runner))
	code = app.exec()
	LOG.info("Exiting with code %s, threads alive: %s", code, ", ".join(thread.name for thread in threading.enumerate()))
	logging.shutdown()
	# Closing the interpreter while her voice or the microphone uses the audio library corrupts the heap
	os._exit(code)

