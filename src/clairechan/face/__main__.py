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

from PySide6.QtCore import QFileSystemWatcher, QMessageLogContext, QTimer, QtMsgType, qInstallMessageHandler
from PySide6.QtNetwork import QLocalSocket
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict

from clairechan import i18n, matrix, modules, parts
from clairechan.config import USER_CONFIG, Config
from clairechan.face import actions
from clairechan.face.actions.agents.children import CHILDREN
from clairechan.face.actions.desktop import service as desktop
from clairechan.face.actions.everyday.alarms import ALARMS
from clairechan.face.actions.report import Answer
from clairechan.face.actions.tools import content, listed
from clairechan.face.assistant import Assistant, Verdict
from clairechan.face.windows import Windows
from clairechan.link import PEER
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
	PEER.attach(socket)

	config = Config.load()
	mixer.name_session(config.name, skins.icon_file(skins.load(config.skin)))
	parts.ORDER[:] = config.modules
	try:
		actions.reload_matrix()
	except ValueError as error:
		modules.problem(f"The tool matrix is broken, so every tool is on: {error}")

	windows =parts.part("windows", Windows)(config)
	assistant = parts.part("assistant", Assistant)(windows.avatar, windows.pill, config)
	windows.wire(assistant)
	if problems := modules.told():
		assistant.on_module_problems(problems)
	assistant.send.connect(type_prompt)
	assistant.speak.connect(say)
	assistant.listening_for_answer.connect(listen_for_answer)
	assistant.answer_settled.connect(lambda: PEER.send("asking", on=False))
	for signal, kind in (
		(assistant.hush, "hush"), (assistant.idle, "compact"), (assistant.restart, "restart_session"),
		(assistant.interrupt, "interrupt"), (assistant.restart_app, "restart_app"), (assistant.free, "free"),
	):
		signal.connect(partial(PEER.send, kind))
	PEER.received.connect(partial(on_message, assistant, windows))
	ALARMS.rang.connect(assistant.on_alarm)
	ALARMS.resume()
	CHILDREN.finished.connect(assistant.on_child_finished)
	CHILDREN.changed.connect(tell_child)
	CHILDREN.refused.connect(tell_refused)
	CHILDREN.resume()
	CHILDREN.keep_rescanning()

	watcher = QFileSystemWatcher([str(USER_CONFIG)])
	saved = QTimer(singleShot=True, interval=SAVED_MS)
	saved.timeout.connect(partial(reload_config, watcher, assistant))
	watcher.fileChanged.connect(saved.start)
	matrix_watcher = watch_matrix(assistant)
	PEER.send("hello", **offered())
	code = app.exec()
	del matrix_watcher
	# Closing the interpreter while her chimes use the audio library corrupts the heap
	os._exit(code)


def offered() -> JsonDict:
	""" The tools of each role and the phrases of the actions the matrix leaves on, which the core gives the sessions and her ears,
	with the matrix and the groups of actions, from which the core denies the sessions the MCP servers switched off. """
	phrases = {name: phrase.pattern for name, phrase in actions.phrases().items()}
	groups = [matrix.group_json(group) | {"tools": [action.name for action in held]} for group, held in actions.GROUPS]
	tools = {"main": listed(child=False), "child": listed(child=True)}
	return {"tools": tools, "phrases": phrases, "matrix": actions.CURRENT[0].as_json(), "groups": groups}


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
		PEER.send("tools", **offered())


def type_prompt(text: str, origin: str) -> None:
	PEER.send("type", text=text, origin=origin)


def tell_child(child: JsonDict) -> None:
	""" Has the core tell the hub what a child session did, which shows it among the conversations. """
	PEER.send("child", **child)


def tell_refused(child_id: str, why: str) -> None:
	PEER.send("child_refused", id=child_id, text=why)


def listen_for_answer(questions: bool) -> None:
	PEER.send("asking", on=True, questions=questions)


def say(text: str, style: int) -> None:
	PEER.send("say", text=text, style=style)


def on_message(assistant: Assistant, windows: Windows, kind: str, fields: JsonDict) -> None:
	""" Reacts to what the core tells: what the session does, what her ears heard, what her voice says. """
	# Her lines follow the language of what was just said to her, which her ears know
	i18n.heard = fields.get("language", i18n.heard)
	match kind:
		case "welcome":
			CHILDREN.tools_url = fields["tools_url"]
			assistant.terminal = fields["terminal"]
			assistant.phone = fields.get("phone", False)
		case "tell_child":
			CHILDREN.tell(fields["id"], fields["text"])
		case "hook":
			assistant.on_hook(fields["event"])
		case "permission":
			assistant.on_permission_request(fields["tool"], fields["input"], fields["title"], verdict(fields["request"]))
		case "settled" if answer := ASKED.get(fields["request"]):
			assistant.on_answered_elsewhere(answer)
		case "permission_expired" if answer := ASKED.get(fields["request"]):
			assistant.on_permission_expired(answer, left_open=fields.get("open", False))
		case "background":
			assistant.on_background(fields["title"], fields["reply"], failed=fields["failed"])
		case "focus":
			assistant.on_focus(busy=fields["busy"])
		case "account_switched":
			assistant.on_account_switched(fields["account"])
		case "woke":
			assistant.on_wake()
		case "held":
			assistant.on_hold()
		case "released":
			assistant.on_release()
		case "unheard":
			assistant.on_unheard()
		case "typing":
			assistant.on_typing()
		case "dictated":
			assistant.on_dictation(fields["value"])
		case "heard":
			assistant.on_command(fields["value"], fields["misheard"])
		case "cancelled":
			assistant.on_cancel()
		case "answered":
			assistant.on_verdict(fields["value"])
		case "replied":
			assistant.on_reply(fields["value"])
		case "speaking":
			vowels = tuple((at, vowel) for at, vowel in fields["vowels"])
			assistant.on_speaking(vowels)
			windows.avatar.speak(vowels)
		case "tool":
			call_tool(assistant, fields)
		case "reason":
			PEER.reply(fields["ask"], reason=desktop.permission(fields["tool"], fields["input"], assistant.config.name))
		case "set_aside":
			assistant.on_set_aside(fields["reason"])
		case "stopped":
			assistant.on_stopped()
		case "session_lost":
			assistant.on_session_lost()
		case "session_stuck":
			assistant.on_session_stuck(fields["screen"])
		case "claude_code_broke":
			assistant.on_claude_code_broke(fields["version"], fields["broken"])
		case "ears_broken" | "module_problems":
			assistant.on_module_problems(fields["value"])
		case "restart_wanted":
			assistant.restart_pending = True
		case "servers":
			actions.SERVERS.clear()
			actions.SERVERS.update(fields["servers"])
			CHILDREN.denied = fields["denied"]
		case "quitting":
			windows.tray.hide()
			assistant.on_quitting(fields["compacting_s"])
		case _:
			LOG.warning("Unknown message from the core: %s", kind)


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
		PEER.send("verdict", request=request, allowed=True, answers=given)
	else:
		PEER.send("verdict", request=request, allowed=given)


def call_tool(assistant: Assistant, call: JsonDict) -> None:
	""" Runs the action a session called as a tool, and replies with what it answers once it has. """
	answer: Future[Answer] = Future()
	answer.add_done_callback(partial(reply_tool, call["ask"]))
	arguments = {name: value if isinstance(value, str) else json.dumps(value) for name, value in call["arguments"].items()}
	assistant.on_tool_call(actions.find(call["name"]), arguments, answer)


def reply_tool(number: int, answer: Future[Answer]) -> None:
	if error := answer.exception():
		PEER.reply(number, content=[{"type": "text", "text": f"It failed: {error!r}"}], isError=True)
	else:
		PEER.reply(number, content=content(answer.result()), isError=False)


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

