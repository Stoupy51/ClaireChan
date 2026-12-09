""" Claire's face: her windows, her reactions and her actions, in a process of its own.

The core (`clairechan.app`) starts it, and starts it again in a second or two to apply a change to its code,
while the session, her ears and her voice go on. What it logs goes to the core, which writes it in the app's log.
"""
# Imports
import faulthandler
import json
import logging
import os
import sys
from concurrent.futures import Future
from dataclasses import fields
from functools import partial
from typing import assert_never

from PySide6.QtCore import QFileSystemWatcher, QMessageLogContext, QTimer, QtMsgType, qInstallMessageHandler
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import QApplication

from clairechan import i18n, matrix, modules, parts
from clairechan.config import USER_CONFIG, Config
from clairechan.face import actions, outdated
from clairechan.face.actions.agents.children import CHILDREN
from clairechan.face.actions.desktop import service as desktop
from clairechan.face.actions.everyday.alarms import ALARMS
from clairechan.face.actions.report import Answer
from clairechan.face.actions.tools import content, listed
from clairechan.face.assistant import Assistant, Verdict
from clairechan.face.windows import Windows
from clairechan.link import PEER, Reply, to_core, to_face
from clairechan.modules import skins
from clairechan.paths import APP_DATA
from clairechan.voice import mixer

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
CONNECT_MS: int = 5000
""" How long the core may take to answer on its socket. """
SAVED_MS: int = 300
""" Quiet time after the config file changed before it is read, as editors write it in several steps. """
ASKED: dict[int, Future[Verdict]] = {}
""" The answers to the permission requests she asks, or will ask in turn, by the number the core gave each. """


# Functions
def run(core: str) -> None:
	""" Shows her and reacts for her until the core, which listens on the local socket called `core`, goes away. """
	logging.basicConfig(stream=sys.stderr, level=logging.WARNING, format="%(levelname)s %(message)s")
	LOG.setLevel(logging.INFO)
	qInstallMessageHandler(log_qt_message)
	faulthandler.enable()
	app = QApplication(sys.argv)
	app.setQuitOnLastWindowClosed(False)
	socket = QLocalSocket()
	socket.connectToServer(core)
	if not socket.waitForConnected(CONNECT_MS):
		sys.exit(f"The core does not answer on {core}")
	socket.disconnected.connect(app.quit)
	PEER.attach(socket, to_face.DECODER.decode)

	config, config_error = Config.start()
	mixer.name_session(config.name, skins.icon_file(skins.load(config.skin)))
	parts.ORDER[:] = config.modules
	try:
		actions.reload_matrix()
	except ValueError as error:
		modules.problem(f"The tool matrix is broken, so every tool is on: {error}")

	windows =parts.part("windows", Windows)(config)
	assistant = parts.part("assistant", Assistant)(windows.avatar, windows.pill, config)
	windows.wire(assistant)
	if config_error:
		assistant.on_config_error(config_error)
	if problems := modules.told():
		assistant.on_module_problems(problems)

	assistant.send.connect(type_prompt)
	assistant.speak.connect(say)
	assistant.listening_for_answer.connect(listen_for_answer)
	assistant.answer_settled.connect(lambda: PEER.send(to_core.Asking(on=False)))
	for signal, message in (
		(assistant.hush, to_core.Hush()), (assistant.idle, to_core.Compact()), (assistant.restart, to_core.RestartSession()),
		(assistant.interrupt, to_core.Interrupt()), (assistant.restart_app, to_core.RestartApp()), (assistant.free, to_core.Free()),
	):
		signal.connect(partial(PEER.send, message))
	PEER.received.connect(partial(on_message, assistant, windows))
	ALARMS.rang.connect(assistant.on_alarm)
	ALARMS.resume()
	CHILDREN.finished.connect(assistant.on_child_finished)
	CHILDREN.changed.connect(PEER.send)
	CHILDREN.refused.connect(tell_refused)
	CHILDREN.resume()
	CHILDREN.keep_rescanning()

	watcher = QFileSystemWatcher([str(USER_CONFIG)])
	saved = QTimer(singleShot=True, interval=SAVED_MS)
	saved.timeout.connect(partial(reload_config, watcher, assistant))
	watcher.fileChanged.connect(saved.start)
	matrix_watcher = watch_matrix(assistant)
	PEER.send(offered(to_core.Hello))
	code = app.exec()
	del matrix_watcher
	# Closing the interpreter while her chimes use the audio library corrupts the heap
	os._exit(code)


def offered[M: to_core.Offer](kind: type[M]) -> M:
	""" The tools of each role and the phrases of the actions the matrix leaves on, which the core gives the sessions and her ears,
	with the matrix and the groups of actions, from which the core denies the sessions the MCP servers switched off. """
	phrases = {name: phrase.pattern for name, phrase in actions.phrases().items()}
	groups = [
		to_core.OfferedGroup(
			id=group.id, title=group.title, theme=group.theme, servers=list(group.servers), vital=group.vital,
			tools=[action.name for action in held],
		) for group, held in actions.GROUPS
	]
	tools = {"main": listed(child=False), "child": listed(child=True)}
	return kind(tools=tools, phrases=phrases, matrix=actions.CURRENT[0].as_json(), groups=groups)


def watch_matrix(assistant: Assistant) -> QFileSystemWatcher:
	""" Applies `tools.toml` whenever it changes: its folder is watched until the file exists, then the file alone. """
	APP_DATA.mkdir(parents=True, exist_ok=True)
	watcher = QFileSystemWatcher([str(matrix.FILE if matrix.FILE.exists() else APP_DATA)])
	saved = QTimer(watcher, singleShot=True, interval=SAVED_MS)
	saved.timeout.connect(partial(reload_matrix, watcher, assistant))
	# The folder also changes as the log is written, which must not keep pushing the reading back
	watcher.directoryChanged.connect(lambda: saved.isActive() or saved.start())
	watcher.fileChanged.connect(saved.start)
	return watcher


def reload_matrix(watcher: QFileSystemWatcher, assistant: Assistant) -> None:
	""" Reads the tool matrix again and, when it changed, has the core give the sessions and her ears what it leaves on. """
	if matrix.FILE.exists():
		watcher.removePaths(watcher.directories())
		watcher.addPath(str(matrix.FILE))
	try:
		changed = actions.reload_matrix()
	except ValueError as error:
		assistant.on_config_error(str(error))
		return
	if changed:
		PEER.send(offered(to_core.Tools))


def type_prompt(text: str, origin: str) -> None:
	PEER.send(to_core.Type(text=text, origin=origin))


def tell_refused(child_id: str, why: str) -> None:
	PEER.send(to_core.ChildRefused(id=child_id, text=why))


def listen_for_answer(questions: bool) -> None:
	PEER.send(to_core.Asking(on=True, questions=questions))


def say(text: str, style: int) -> None:
	PEER.send(to_core.Say(text=text, style=style))


def on_message(assistant: Assistant, windows: Windows, message: to_face.Message) -> None:
	""" Reacts to what the core tells: what the session does, what her ears heard, what her voice says. """
	# Her lines follow the language of what was just said to her, which her ears know
	if isinstance(message, to_face.Ear):
		i18n.heard = message.language
	match message:
		case to_face.Welcome(tools_url=tools_url, terminal=terminal, phone=phone):
			CHILDREN.tools_url = tools_url
			assistant.terminal = terminal
			assistant.phone = phone
		case to_face.TellChild(id=child_id, text=text):
			CHILDREN.tell(child_id, text)
		case to_face.Hook(event=event):
			assistant.on_hook(event)
		case to_face.Permission(request=request, tool=tool, input=tool_input, title=title):
			assistant.on_permission_request(tool, tool_input, title, verdict(request))
		case to_face.Settled(request=request) if request in ASKED:
			assistant.on_answered_elsewhere(ASKED[request])
		case to_face.PermissionExpired(request=request, open=left_open) if request in ASKED:
			assistant.on_permission_expired(ASKED[request], left_open=left_open)
		case to_face.Settled() | to_face.PermissionExpired():
			pass  # Her own answer settled it already
		case to_face.Background(title=title, reply=reply, failed=failed):
			assistant.on_background(title, reply, failed=failed)
		case to_face.Focus(busy=busy):
			assistant.on_focus(busy=busy)
		case to_face.AccountSwitched(account=account):
			assistant.on_account_switched(account)
		case to_face.Woke():
			assistant.on_wake()
		case to_face.Held():
			assistant.on_hold()
		case to_face.Released():
			assistant.on_release()
		case to_face.Unheard():
			assistant.on_unheard()
		case to_face.Typing():
			assistant.on_typing()
		case to_face.Dictated(value=text):
			assistant.on_dictation(text)
		case to_face.Heard(value=text, misheard=misheard):
			assistant.on_command(text, misheard)
		case to_face.Cancelled():
			assistant.on_cancel()
		case to_face.Answered(value=allowed):
			assistant.on_verdict(allowed)
		case to_face.Replied(value=text):
			assistant.on_reply(text)
		case to_face.Speaking(vowels=vowels):
			assistant.on_speaking(vowels)
			windows.avatar.speak(vowels)
		case to_face.Tool():
			call_tool(assistant, message)
		case to_face.Reason(ask=ask, tool=tool, input=tool_input):
			PEER.send(Reply(to=ask, reason=desktop.permission(tool, tool_input, assistant.config.name)))
		case to_face.SetAside(reason=reason):
			assistant.on_set_aside(reason)
		case to_face.Stopped():
			assistant.on_stopped()
		case to_face.SessionLost():
			assistant.on_session_lost()
		case to_face.SessionStuck(screen=screen):
			assistant.on_session_stuck(screen)
		case to_face.ClaudeCodeBroke(version=version, broken=broken):
			assistant.on_claude_code_broke(version, broken)
		case to_face.HubOutdated():
			outdated.tell_hub_outdated(assistant)
		case to_face.EarsBroken(value=problems) | to_face.ModuleProblems(value=problems):
			assistant.on_module_problems(problems)
		case to_face.RestartWanted():
			assistant.restart_pending = True
		case to_face.Servers(servers=servers, denied=denied):
			actions.SERVERS.clear()
			actions.SERVERS.update(servers)
			CHILDREN.denied = denied
		case to_face.Quitting(compacting_s=compacting_s):
			windows.tray.hide()
			assistant.on_quitting(compacting_s)
		case _:
			assert_never(message)


def verdict(request: int) -> Future[Verdict]:
	""" The answer to a permission request the core holds: what it is set to, or its cancellation, goes back to the core. """
	answer: Future[Verdict] = Future()
	ASKED[request] = answer
	answer.add_done_callback(partial(send_verdict, request))
	return answer


def send_verdict(request: int, answer: Future[Verdict]) -> None:
	ASKED.pop(request, None)
	given = None if answer.cancelled() else answer.result()
	if isinstance(given, dict):
		PEER.send(to_core.Verdict(request=request, allowed=True, answers=given))
	else:
		PEER.send(to_core.Verdict(request=request, allowed=given))


def call_tool(assistant: Assistant, call: to_face.Tool) -> None:
	""" Runs the action a session called as a tool, and replies with what it answers once it has. """
	answer: Future[Answer] = Future()
	answer.add_done_callback(partial(reply_tool, call.ask))
	arguments = {name: value if isinstance(value, str) else json.dumps(value) for name, value in call.arguments.items()}
	assistant.on_tool_call(actions.find(call.name), arguments, answer)


def reply_tool(number: int, answer: Future[Answer]) -> None:
	if error := answer.exception():
		PEER.send(Reply(to=number, content=[{"type": "text", "text": f"It failed: {error!r}"}], is_error=True))
	else:
		PEER.send(Reply(to=number, content=content(answer.result())))


def reload_config(watcher: QFileSystemWatcher, assistant: Assistant) -> None:
	""" Applies the saved config to what her face holds of it. The core gives it to her ears and her voice. """
	# Editors save by replacing the file, which drops it from the watch
	watcher.addPath(str(USER_CONFIG))
	try:
		config = Config.load()
	# Whatever the user wrote there: a broken table, a regex that does not compile, a word where a number goes
	except Exception as error:
		assistant.on_config_error(f"{type(error).__name__}: {error}")
		return
	changed = [field.name for field in fields(Config) if getattr(config, field.name) != getattr(assistant.config, field.name)]
	if changed:
		assistant.on_config(config, changed)


def log_qt_message(kind: QtMsgType, _context: QMessageLogContext, message: str) -> None:
	if kind not in (QtMsgType.QtDebugMsg, QtMsgType.QtInfoMsg):
		logging.warning("Qt %s: %s", kind.name, message)


if __name__ == "__main__":
	run(sys.argv[1])

