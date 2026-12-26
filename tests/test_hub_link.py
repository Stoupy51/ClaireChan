""" The PC app's core as the hub's runner: the phone's prompts run in her sessions, and her conversations show on the hub. """
# Imports
import asyncio
import base64
import dataclasses
import json
import subprocess
import sys
import threading
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace

import msgspec
import pytest
import recording
from claude_hooks import event
from hub_clients import copied, decoded
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from test_shell_tasks import launched, prompted, write
from waiting import WAIT_S, eventually, eventually_async
from websockets.exceptions import ConnectionClosedError

from clairechan.app.hub_link import link as link_module
from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.app.permissions import OpenRequest, Permissions
from clairechan.app.sessions import session as session_module
from clairechan.app.sessions.cut import CutTurns
from clairechan.app.sessions.session import Session
from clairechan.claude_code import CONFIG_VAR, hooks, panels, terminal, transcripts
from clairechan.config import Config
from clairechan.conversations import usage_log
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.registry import Conversation, Registry, full_listing, pick
from clairechan.hub.clients import MESSAGE_BYTES
from clairechan.hub_protocol import events as agent_events, shell_tasks, sisters, to_hub, to_runner
from clairechan.hub_protocol.steps import digests
from clairechan.link import PEER, to_core, to_face
from clairechan.voice import audio
from clairechan.voice.correction import Corrector
from clairechan.voice.listener import Listener

# Constants
PICTURE: JsonDict = {"type": "image/png", "data": "iVBO"}
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_claude.py")


# Classes
class FakeSession(QObject):
	""" Stands in for a session, keeping the prompts it is sent. """

	def __init__(self, conversation: Conversation) -> None:
		super().__init__()
		self.conversation = conversation
		self.account = Account("test", config=Path("no-config"))
		self.sent: list[str] = []
		self.answers: list[tuple[str, bool | None]] = []
		self.occupied = True
		self.stopped = 0
		self.measured = 0
		self.backgrounded = 0
		self.started_at = 0.0
		self.choice = conversation.choice

	def send(self, prompt: str, images: object = ()) -> None:
		self.sent.append(prompt)

	def answer(self, request: str, _tool_input: JsonDict, *, allowed: bool | None, answers: dict[str, str] | None = None) -> None:
		self.answers.append((request, allowed))

	def stop(self) -> None:
		self.stopped += 1

	def background(self) -> None:
		self.backgrounded += 1

	def measure(self) -> None:
		self.measured += 1


class FakeEars:
	""" Stands in for her ears, whose corrector keeps what Whisper wrote of the requests Haiku corrected. """

	def __init__(self) -> None:
		self.corrector = Corrector()


class FakeCore:
	""" Stands in for the app's core: its registry, its sessions and the permission requests they wait on. """

	def __init__(self, registry: Registry) -> None:
		self.switches: list[tuple[str, bool]] = []
		self.registry = registry
		self.cut = CutTurns(self)  # type: ignore[arg-type]
		self.sessions: dict[str, FakeSession] = {}
		self.permissions = Permissions(registry, None)
		self.listener = FakeEars()
		home = registry.file.parent / "codex"
		home.mkdir(exist_ok=True)
		catalog = '{"models":[{"slug":"gpt-6.3-astra","visibility":"list"}]}'
		(home / "models_cache.json").write_text(catalog, encoding="utf-8")
		self.pool = Pool([Account("perso", home / "perso"), Account("pro", home / "pro"), Account("openai", home, engine="codex")])

	def session_of(self, conversation: Conversation) -> Session:
		return self.sessions.setdefault(conversation.id, FakeSession(conversation))  # type: ignore[return-value]

	def forget(self, conversation_id: str) -> None:
		self.registry.remove(conversation_id)

	def drop(self, session: Session) -> None:
		del self.sessions[session.conversation.id]

	def clear(self, conversation_id: str, session_id: str) -> None:
		if conversation := self.registry.get(conversation_id):
			conversation.session = session_id
		self.sessions.pop(conversation_id, None)

	def listen_to(self, conversation: Conversation) -> None:
		self.registry.focus(conversation)

	def detach(self) -> None:
		self.registry.detach()

	def matrix_tree(self) -> JsonDict:
		return {"revision": len(self.switches), "off": [path for path, on in self.switches if not on], "themes": []}

	def set_switch(self, path: str, *, on: bool) -> None:
		self.switches.append((path, on))

	def appearance(self) -> JsonDict:
		return {"name": "Ana", "skin": "plain", "face": "data:image/png;base64,AAAA"}


# Functions
@pytest.fixture
def bridge(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[tuple[HubBridge, FakeCore, list[JsonDict]]]:
	sent: list[JsonDict] = []
	link = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path)

	def send(_link: HubLink, message: to_hub.Frame) -> None:
		text = to_hub.ENCODER.encode(message).decode()
		recording.RECORDER.wire(recording.RUNNER_TO_HUB, text)
		sent.append(json.loads(text))

	monkeypatch.setattr(HubLink, "send", send)
	monkeypatch.setattr(agent_events, "HOME", tmp_path / "home")
	core = FakeCore(Registry(tmp_path / "conversations.json", tmp_path / "session_id"))
	yield HubBridge(link, core), core, sent  # type: ignore[arg-type]


def test_the_pc_answers_where_the_items_dropped_into_the_hubs_page_lie_without_the_qt_thread(
	app: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
	class Socket:
		def __init__(self) -> None:
			self.sent: list[JsonDict] = []

		async def send(self, message: str) -> None:
			recording.RECORDER.wire(recording.RUNNER_TO_HUB, message)
			self.sent.append(json.loads(message))

	link, socket = HubLink("token", "wss://hub.test/ws/runner"), Socket()
	link.socket = socket
	relayed: list[to_runner.Message] = []
	link.received.connect(relayed.append)
	def locate_shown(items: list[to_runner.Dropped]) -> list[str]:
		return [f"D:\\{item.name}" for item in items]

	monkeypatch.setattr(link_module, "locate_shown", locate_shown)
	asyncio.run(link.handle(decoded({"kind": "locate", "request": "3", "items": [{"name": "site", "folder": True}]})))
	assert socket.sent == [{"kind": "located", "request": "3", "paths": ["D:\\site"]}]

	# File Explorer is asked to select a file that is there, in one string since it does not read the argument quoted whole
	opened: list[str] = []
	monkeypatch.setattr(subprocess, "Popen", opened.append)
	shot = tmp_path / "my pictures" / "shot, one.png"
	shot.parent.mkdir()
	shot.write_bytes(b"")
	there, gone = shot.as_posix(), str(tmp_path / "gone.png")
	for path in (there, gone):
		asyncio.run(link.handle(decoded({"kind": "reveal", "path": path})))
	assert opened == [f'explorer.exe /select,"{shot}"']
	assert [(sent["request"], sent["paths"]) for sent in socket.sent[1:]] == [(there, [there]), (gone, [])]
	assert relayed == []


def test_the_pcs_whisper_writes_a_dictation_of_the_hub_in_the_language_of_her_ears(
	app: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
	languages: list[str | None] = []

	class Whisper:
		hf_tokenizer = SimpleNamespace(encode=lambda text: SimpleNamespace(ids=text.split()))  # pyright: ignore[reportUnknownLambdaType, reportUnknownMemberType]

		def transcribe(self, sound: object, *, language: str | None, **_: object) -> tuple[list[SimpleNamespace], SimpleNamespace]:
			languages.append(language)
			return [SimpleNamespace(text="Deux armes dual wield.")], SimpleNamespace(language=language, language_probability=1.0)

	class Socket:
		def __init__(self) -> None:
			self.sent: list[JsonDict] = []

		async def send(self, message: str) -> None:
			recording.RECORDER.wire(recording.RUNNER_TO_HUB, message)
			self.sent.append(json.loads(message))

	monkeypatch.setattr(audio, "load_whisper", Whisper)
	link, socket = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), Socket()
	link.socket, link.listener = socket, Listener(dataclasses.replace(Config.load(), language="fr"))
	sound = base64.b64encode(bytes(3200)).decode()

	async def ask() -> None:
		await link.handle(decoded({"kind": "transcribe", "request": "7", "sound": sound}))
		await eventually_async(lambda: socket.sent, "the words to reach the hub")

	asyncio.run(ask())
	assert socket.sent == [{"kind": "transcribed", "request": "7", "text": "Deux armes dual wield."}]
	assert languages == ["fr"]


def test_what_ended_while_the_hub_was_out_of_reach_reaches_it_in_order_once_it_is_back(
	app: QApplication, tmp_path: Path,
) -> None:
	class Socket:
		def __init__(self) -> None:
			self.sent: list[JsonDict] = []

		async def send(self, message: str) -> None:
			self.sent.append(json.loads(message))

	class ClosedHub:
		async def send(self, message: str) -> None:
			raise ConnectionClosedError(None, None)

	link, socket = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), Socket()
	# Told as the hub closes the connection, before the PC sees it closed
	link.socket = ClosedHub()
	link.tell("c1", to_hub.Reply(text="Done."))
	eventually(lambda: link.missed, "the reply to be kept")
	link.socket = None
	link.tell("c1", to_hub.Died())
	link.tell("c2", to_hub.Expired(request="7"))
	link.tell("c2", to_hub.Failed(text="Stopped."))

	async def reconnect() -> None:
		link.socket = socket
		await link.connected()
		await eventually_async(lambda: len(events_of(socket.sent)) == 4, "what ended to reach the hub")

	asyncio.run(reconnect())
	assert events_of(socket.sent) == [("c1", "reply"), ("c1", "died"), ("c2", "expired"), ("c2", "failed")]


def hook(name: str, **fields: object) -> hooks.Event:
	return event(name, **{"cwd": str(agent_events.HOME), **fields})


def test_a_prompt_from_the_phone_runs_in_her_session_and_its_turn_is_not_announced_on_the_pc(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	focused = core.registry.focused
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "title": "Courses", "text": "Ajoute du lait."}))
	conversation = core.registry.get("phone-1")
	assert conversation and conversation.title == "Courses"
	assert core.registry.focused == focused
	assert core.sessions["phone-1"].sent == ["Ajoute du lait."]

	assert hub.on_hook(conversation, hook("UserPromptSubmit", prompt="Ajoute du lait.")) is False
	assert sent == []
	assert hub.on_hook(conversation, hook("Stop", last_assistant_message="C'est noté.")) is True
	assert sent == []


def test_a_model_picked_on_the_hub_is_kept_for_the_conversation(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path,
) -> None:
	hub, _core, _sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "Salut."}))
	hub.on_message(decoded({"kind": "model", "conversation": "phone-1", "model": "haiku", "effort": "low"}))

	kept = Registry(tmp_path / "conversations.json", tmp_path / "session_id").get("phone-1")
	assert kept and (kept.model, kept.effort) == ("haiku", "low")


def test_what_is_sent_to_a_sister_session_reaches_her_face_with_its_pictures_saved_as_files(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	hub, _, sent = bridge
	told: list[msgspec.Struct] = []

	def send(message: msgspec.Struct) -> None:
		told.append(message)

	monkeypatch.setattr(PEER, "send", send)
	monkeypatch.setattr(agent_events, "CAPTURES", tmp_path)
	picture = {"type": "image/png", "data": "iVBO"}
	hub.on_message(decoded({"kind": "child_prompt", "conversation": "child-ab12", "text": "Regarde.", "images": [picture]}))
	saved = next(tmp_path.glob("pasted-*.png"))
	assert saved.read_bytes() == base64.b64decode("iVBO")
	assert told == [to_face.TellChild(id="ab12", text=f"Regarde. (pictures: {saved})")]
	# One the hub lists whose job is gone, as a restart of the PC may leave it, starts again on its session for the message
	gone = {"id": "child-ef56", "title": "Vieille", "runner": "pc", "session": "s2", "child": "done"}
	hub.on_message(decoded({"kind": "conversation", **gone}))
	hub.on_message(decoded({"kind": "child_prompt", "conversation": "child-ef56", "text": "Reprends.", "images": []}))
	started = told.pop()
	assert isinstance(started, to_face.MakeChild) and (started.conversation.session, started.text) == ("s2", "Reprends.")

	hub.on_message(decoded({"kind": "model", "conversation": "child-ab12", "model": "sonnet", "autocompact": 700_000}))
	hub.on_message(decoded({"kind": "model", "conversation": "child-ab12", "account": "Fabien"}))
	hub.on_message(decoded({"kind": "background", "conversation": "child-ab12"}))
	hub.on_message(decoded({"kind": "stop", "conversation": "child-ab12"}))
	answers = {"Which one?": "Blue"}
	hub.on_message(decoded({"kind": "verdict", "conversation": "child-ab12", "request": "r1", "allowed": True, "answers": answers}))
	assert told[1:] == [
		to_face.RestartChild(id="ab12", model="sonnet", effort="", window=700_000),
		to_face.RestartChild(id="ab12", model="", effort="", window=0, account="Fabien"),
		to_face.PressChild(id="ab12", key=terminal.BACKGROUND), to_face.PressChild(id="ab12", key=terminal.ESCAPE),
		to_face.AnswerChild(id="ab12", request="r1", allowed=True, answers=answers),
	]

	# Opened on the hub, a session no run of the app has followed yet, as after a reboot, is told with what it runs with
	job = tmp_path / "codex" / "pro" / "jobs" / "ab12" / "state.json"
	job.parent.mkdir(parents=True)
	flags = ["--effort", "max", "--model", "claude-opus-5-6"]
	job.write_text(json.dumps({"respawnFlags": flags}), encoding="utf-8")
	hub.on_message(decoded({"kind": "context", "conversation": "child-ab12"}))
	assert [sent[-1][key] for key in ("conversation", "model", "effort")] == ["child-ab12", "opus", "max"]


def test_a_sister_session_whose_process_ended_becomes_a_conversation_of_the_account_that_holds_it(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	hub, core, sent = bridge
	told: list[msgspec.Struct] = []
	monkeypatch.setattr(PEER, "send", told.append)
	transcript = tmp_path / "codex" / "pro" / "projects" / "p" / "s1.jsonl"
	transcript.parent.mkdir(parents=True)
	transcript.write_text("{}", encoding="utf-8")
	entry = {
		"id": "child-ab12", "title": "Tests", "runner": "pc", "session": "s1", "cwd": "D:/dev", "child": "done", "model": "opus",
		"effort": "max",
	}
	hub.on_message(decoded({"kind": "conversations", "conversations": [entry]}))
	hub.on_child(to_core.Child(id="ab12", name="Tests", state="done", session="s1"))
	hub.on_message(decoded({"kind": "promote", "conversation": "child-ab12"}))
	assert told == [to_face.ReleaseChild(id="ab12")] and not core.registry.get("child-ab12")

	hub.on_child(to_core.Child(id="ab12", name="", state="released"))
	kept = Registry(tmp_path / "conversations.json", tmp_path / "session_id").get("child-ab12")
	assert kept and (kept.title, kept.session, kept.account, kept.cwd) == ("Tests", "s1", "pro", "D:/dev")
	assert (kept.model, kept.effort) == ("opus", "max")
	assert sent[-2:] == [
		{"kind": "adopt", "conversation": "child-ab12", "title": "Tests"},
		{"kind": "event", "conversation": "child-ab12", "event": {"kind": "session", "session": "s1", "account": "pro"}},
	]
	assert not hub.child_sessions


def test_a_conversation_of_the_pc_becomes_a_sister_session_her_face_starts_and_takes_what_the_hub_asks_from_then_on(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], monkeypatch: pytest.MonkeyPatch,
) -> None:
	hub, core, sent = bridge
	told: list[msgspec.Struct] = []
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "Salut."}))
	monkeypatch.setattr(PEER, "send", told.append)
	entry = {"id": "phone-1", "title": "Tests", "runner": "pc", "session": "s1", "cwd": "D:/dev", "child": "", "account": "pro"}
	hub.on_message(decoded({"kind": "conversations", "conversations": [entry]}))
	hub.on_message(decoded({"kind": "stop", "conversation": "phone-1"}))
	hub.on_message(decoded({"kind": "promote", "conversation": "phone-1"}))
	[made] = told
	assert isinstance(made, to_face.MakeChild) and (made.conversation.id, made.conversation.session) == ("phone-1", "s1")
	assert not core.registry.get("phone-1")

	# Her face pairs the job it started with the conversation, whose history the hub keeps
	sisters.keep_made("ab12", sisters.Made("phone-1", "s1", lines=4))
	hub.on_child(to_core.Child(id="ab12", name="Tests", state=sisters.MADE_STATE, session="s1", cwd="D:/dev"))
	assert [sent[-1][key] for key in ("kind", "conversation", "state", "session")] == ["child", "phone-1", "made", "s1"]
	hub.on_message(decoded({"kind": "conversation", **entry, "child": "done"}))
	hub.on_message(decoded({"kind": "stop", "conversation": "phone-1"}))
	assert told[1:] == [to_face.PressChild(id="ab12", key=terminal.ESCAPE)]


def test_a_phone_prompt_typed_with_the_paths_of_its_pictures_is_not_shown_twice(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	picture = {"type": "image/png", "data": "iVBO"}
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "Et ça ?", "images": [picture]}))
	conversation = core.registry.get("phone-1")
	assert conversation
	assert hub.on_hook(conversation, hook("UserPromptSubmit", prompt="Et ça ? (pictures: C:/captures/pasted-1.png)")) is False
	assert sent == []


def test_a_phone_prompt_that_claude_code_echoes_inside_a_paste_block_is_not_shown_twice(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "Ok, alors.\nSuite."}))
	conversation = core.registry.get("phone-1")
	assert conversation
	echo = '\n\n<pasted_content id="7fdb">\nOk, alors.\nSuite. (pictures: C:/captures/pasted-1.png)\n</pasted_content id="7fdb">\n'
	assert hub.on_hook(conversation, hook("UserPromptSubmit", prompt=echo)) is False
	assert sent == []


def test_a_phone_prompt_sent_while_she_rests_is_shown_once_even_a_picture_sent_alone(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	picture = {"type": "image/png", "data": "iVBO"}
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "", "images": [picture]}))
	conversation = core.registry.get("phone-1")
	assert conversation
	assert hub.on_hook(conversation, hook("UserPromptSubmit", prompt="")) is False
	hub.on_hook(conversation, hook("Stop", last_assistant_message="Je vois."))

	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "C'est bon."}))
	assert hub.on_hook(conversation, hook("UserPromptSubmit", prompt="C'est bon.")) is False
	assert steps(sent, "prompt") == []
	assert hub.from_hub["phone-1"] == []


def test_a_phone_prompt_sent_during_a_turn_is_shown_once_when_the_turn_takes_it(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "", "images": [PICTURE]}))
	conversation = core.registry.get("phone-1")
	assert conversation
	hub.on_hook(conversation, hook("UserPromptSubmit", prompt=""))
	hub.on_hook(conversation, hook("PreToolUse", tool_name="Bash", tool_input={"command": "ls"}, tool_use_id="t1"))
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "Et les tiroirs aussi."}))
	hub.on_hook(conversation, hook("PreToolUse", tool_name="Bash", tool_input={"command": "ls -a"}, tool_use_id="t2"))
	assert hub.on_hook(conversation, hook("UserPromptSubmit", prompt="Et les tiroirs aussi.")) is False
	assert core.sessions["phone-1"].sent == ["", "Et les tiroirs aussi."]
	assert steps(sent, "prompt") == []


def test_after_a_picture_sent_alone_her_own_prompts_still_reach_the_hub_apart_from_the_users(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	hub.on_message(decoded({"kind": "prompt", "conversation": conversation.id, "text": "", "images": [PICTURE]}))
	hub.on_hook(conversation, hook("UserPromptSubmit", prompt=""))
	report = "La session petite sœur tests (c-1) a fini son tour : lis son rapport.md."
	hub.expect(conversation, report, "child")
	hub.on_hook(conversation, hook("UserPromptSubmit", prompt=report))
	hub.on_hook(conversation, hook("UserPromptSubmit", prompt="Lance les tests."))
	prompts = [(message["text"], message.get("origin")) for message in steps(sent, "prompt")]
	assert prompts == [(report, "child"), ("Lance les tests.", None)]


def steps(sent: list[JsonDict], kind: str) -> list[JsonDict]:
	""" What the bridge told of its conversations, of one `kind`, each step with the conversation it is about. """
	return [
		{"conversation": message["conversation"], **message["event"]}
		for message in sent if message["kind"] == "event" and message["event"]["kind"] == kind
	]


def test_her_session_tells_what_fills_its_context_when_the_phone_asks(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, _sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "title": "Courses", "text": "Ajoute du lait."}))
	hub.on_message(decoded({"kind": "context", "conversation": "phone-1"}))
	assert core.sessions["phone-1"].measured == 1

	hub.on_message(decoded({"kind": "context", "conversation": "never-run"}))
	assert core.sessions["phone-1"].measured == 1
	assert "never-run" not in core.sessions


def test_a_sister_session_tells_what_fills_its_context_from_a_copy_of_it_when_the_phone_asks(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	hub, core, sent = bridge
	seen = tmp_path / "seen.jsonl"
	# The session is one of the second account's: a copy run on another would not find it
	write(core.pool.accounts[1].projects / "site" / "s1.jsonl", prompted())
	code = "import os, runpy, sys; assert os.environ['CLAUDE_CONFIG_DIR'].endswith('pro'); sys.argv = sys.argv[1:]; "
	code += "runpy.run_path(sys.argv[0], run_name='__main__')"
	monkeypatch.setattr(session_module, "COMMAND", (sys.executable, "-c", code, str(FAKE_CLAUDE), str(seen)))
	hub.on_child(to_core.Child(id="ab12", name="Tests", state="running", session="s1", cwd=str(tmp_path)))
	eventually(lambda: steps(sent, "live"), "how far the sister is, read from the same transcript")
	hub.on_message(decoded({"kind": "context", "conversation": "child-ab12"}))
	[measured] = eventually(lambda: steps(sent, "context"), "the sister session's context")
	assert (measured["conversation"], measured["used"]) == ("child-ab12", 1200)


def test_the_pc_tells_how_far_a_turn_is_at_its_steps_and_answers_the_commands_it_runs(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	hub, core, sent = bridge
	monkeypatch.setattr(shell_tasks, "SETTLE_S", 0)
	monkeypatch.setattr(transcripts, "PROJECTS", tmp_path / "projects")
	transcript = tmp_path / "projects" / "site" / "s1.jsonl"
	write(transcript, prompted(), *launched("b1", "npm run dev > dev.log", tmp_path))
	(tmp_path / "dev.log").write_text("ready", encoding="utf-8")
	conversation = core.registry.adopt("phone-1", "Site", "s1", "")
	core.session_of(conversation)

	hub.on_hook(conversation, hook("PreToolUse", tool_name="Read", tool_input={}, tool_use_id="t1", transcript_path=str(transcript)))
	[live] = eventually(lambda: steps(sent, "live"), "how far the turn is")
	assert (live["conversation"], live["tokens"], live["tasks"]) == ("phone-1", 400, 1)

	hub.on_message(decoded({"kind": "tasks", "conversation": "phone-1", "request": "r1", "task": "b1"}))
	[answer] = eventually(lambda: [message for message in sent if message["kind"] == "tasks"], "the commands")
	assert [(task["id"], task["status"]) for task in answer["tasks"]] == [("b1", "running")]
	assert [(Path(file["path"]).name, file["text"]) for file in answer["files"]] == [("dev.log", "ready")]


def test_a_conversation_its_session_resumes_is_not_told_its_history_again(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path,
) -> None:
	hub, core, _sent = bridge
	history = "User: Range le Bureau.\nClaire: C'est rangé.\n"
	held = core.sessions["held"] = FakeSession(core.registry.adopt("held", "", "s1", ""))
	held.account = Account("test", config=tmp_path / "account")
	transcript = tmp_path / "account" / "projects" / "C--site" / "s1.jsonl"
	transcript.parent.mkdir(parents=True)
	transcript.touch()
	hub.on_message(decoded({"kind": "prompt", "conversation": "held", "session": "s1", "text": "Et la cuisine ?", "history": history}))
	assert core.sessions["held"].sent == ["Et la cuisine ?"]
	hub.on_message(decoded({"kind": "prompt", "conversation": "new", "text": "Et la cuisine ?", "history": history}))
	assert core.sessions["new"].sent == [history + "Et la cuisine ?"]
	hub.on_message(decoded({"kind": "prompt", "conversation": "held", "moved": True, "text": "Merci.", "history": history}))
	assert core.sessions["held"].sent[-1] == history + "Merci."


def test_a_conversation_whose_session_left_no_transcript_here_is_told_its_history(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, _sent = bridge
	history = "User: Range le Bureau.\nClaire: C'est rangé.\n"
	hub.on_message(decoded({"kind": "prompt", "conversation": "away", "session": "s1", "text": "Et la cuisine ?", "history": history}))
	assert core.sessions["away"].sent == [history + "Et la cuisine ?"]


def test_a_clear_tells_the_session_that_follows_its_history_again(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, _sent = bridge
	history = "User: Range le Bureau.\nClaire: C'est rangé.\n"
	hub.on_message(decoded({"kind": "prompt", "conversation": "held", "session": "s1", "text": "Et la cuisine ?", "history": history}))
	hub.on_message(decoded({"kind": "prompt", "conversation": "held", "session": "s1", "text": "Et le salon ?", "history": history}))
	fresh: JsonDict = {"kind": "prompt", "conversation": "held", "session": "fresh"}
	hub.on_message(decoded(fresh | {"text": to_runner.CLEAR}))
	hub.on_message(decoded(fresh | {"text": "Et la cuisine ?", "history": history}))
	assert core.sessions["held"].sent == [history + "Et la cuisine ?"]


def test_a_spoken_prompt_shows_on_the_hub_with_its_conversation(bridge: tuple[HubBridge, FakeCore, list[JsonDict]]) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	conversation.title = "Le projet"
	hub.on_focus()
	sent.clear()
	assert hub.on_hook(conversation, hook("UserPromptSubmit", prompt="Lance les tests.")) is False
	assert sent == [
		{"kind": "adopt", "conversation": conversation.id, "title": "Le projet"},
		{"kind": "event", "conversation": conversation.id, "event": {"kind": "prompt", "text": "Lance les tests."}},
	]
	assert hub.on_hook(conversation, hook("Stop", last_assistant_message="Ils passent.")) is False


def test_only_a_spoken_prompt_haiku_corrected_carries_what_whisper_heard_to_the_hub(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	core.listener.corrector.misheard.append(("Relis la PR de Kubernetes.", "Relis la PR de Cubernetis."))
	for prompt in ("Relis la PR de Kubernetes.", "Tapé au clavier, déjà juste."):
		hub.on_hook(conversation, hook("UserPromptSubmit", prompt=prompt))
		hub.on_hook(conversation, hook("Stop", last_assistant_message="Fait."))
	prompts = steps(sent, "prompt")
	assert [message.get("heard") for message in prompts] == ["Relis la PR de Cubernetis.", None]
	assert [message["text"] for message in prompts] == ["Relis la PR de Kubernetes.", "Tapé au clavier, déjà juste."]


def test_a_prompt_the_app_wrote_shows_on_the_hub_as_the_apps_and_the_next_one_as_the_users(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	report = "La session petite sœur tests (c-1) a fini son tour : lis son rapport.md."
	hub.expect(conversation, report, "child")
	hub.on_hook(conversation, hook("UserPromptSubmit", prompt=report))
	hub.on_hook(conversation, hook("UserPromptSubmit", prompt=report))
	prompts = steps(sent, "prompt")
	assert [prompt.get("origin") for prompt in prompts] == ["child", None]


def test_a_permission_answered_on_the_phone_reaches_the_session_and_settles_her_face(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, _sent = bridge
	session = core.session_of(core.registry.current())
	shown = to_face.Permission(request=3, tool="Bash", input={"command": "git push"}, title="")
	core.permissions.open[3] = OpenRequest(session, "r1", shown)
	settled: list[int] = []
	hub.settled.connect(settled.append)
	hub.on_message(decoded({"kind": "verdict", "conversation": core.registry.focused, "request": "r1", "allowed": True}))
	hub.on_message(decoded({"kind": "verdict", "conversation": core.registry.focused, "request": "r1", "allowed": False}))
	assert core.sessions[core.registry.focused].answers == [("r1", True)]
	assert settled == [3]


def test_a_conversation_renamed_or_deleted_on_the_phone_is_too_on_the_pc(bridge: tuple[HubBridge, FakeCore, list[JsonDict]]) -> None:
	hub, core, _sent = bridge
	spoken = core.registry.current()
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "title": "Courses", "text": "Ajoute du lait."}))
	hub.on_message(decoded({"kind": "rename", "conversation": "phone-1", "title": "Liste de courses"}))
	assert (core.registry.get("phone-1") or Conversation("")).title == "Liste de courses"
	hub.on_message(decoded({"kind": "forget", "conversation": "phone-1"}))
	assert core.registry.get("phone-1") is None
	assert core.registry.current() is spoken

	hub.on_message(decoded({"kind": "forget", "conversation": spoken.id}))
	assert core.registry.current() is not spoken



def test_the_phone_has_her_voice_talk_to_a_conversation_of_the_hub(bridge: tuple[HubBridge, FakeCore, list[JsonDict]]) -> None:
	hub, core, _sent = bridge
	entry: JsonDict = {"id": "h1", "session": "s1", "account": "openai", "runner": "other", "cwd": "C:/project"}
	hub.on_message(decoded({"kind": "conversations", "conversations": [entry]}))
	hub.on_message(decoded({"kind": "focus", "conversation": "h1"}))
	current = Registry(core.registry.file, core.registry.session_id).current()
	assert (current.id, current.account, current.session, current.cwd) == ("h1", "openai", "s1", "C:/project")
	hub.on_message(decoded({"kind": "focus", "conversation": "unknown"}))
	assert core.registry.focused == "h1"


def test_the_hub_is_told_which_conversation_her_voice_talks_to(bridge: tuple[HubBridge, FakeCore, list[JsonDict]]) -> None:
	hub, core, sent = bridge
	core.registry.current().title = "Le projet"
	hub.adopt_all()
	assert sent[-1] == {"kind": "focus", "conversation": core.registry.focused}


def test_the_session_kept_ready_shows_on_the_hub_only_once_it_ran_a_turn(bridge: tuple[HubBridge, FakeCore, list[JsonDict]]) -> None:
	hub, core, sent = bridge
	core.registry.conversations.append(ready := Conversation("ready", session="th1"))
	adopted: JsonDict = {"kind": "adopt", "conversation": "ready", "title": ""}
	hub.adopt_all()
	assert adopted not in sent

	core.registry.touch(ready)
	hub.adopt_all()
	assert adopted in sent


def test_detached_from_the_phone_her_next_request_starts_a_new_conversation_shown_once_it_runs(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	attached = core.registry.current()
	attached.title = "Le projet"
	hub.on_message(decoded({"kind": "focus", "conversation": ""}))
	blank = core.registry.current()
	assert blank is not attached
	hub.on_focus()
	assert sent[-1] == {"kind": "focus", "conversation": ""}

	hub.on_message(decoded({"kind": "focus", "conversation": ""}))
	assert core.registry.current() is blank
	hub.on_hook(blank, hook("UserPromptSubmit", prompt="Quelle heure est-il ?"))
	assert {"kind": "focus", "conversation": blank.id} in sent


def test_her_voice_lists_the_hubs_conversations_too_and_picks_one(bridge: tuple[HubBridge, FakeCore, list[JsonDict]]) -> None:
	hub, core, _sent = bridge
	core.registry.current().title = "Le projet"
	entries: list[JsonDict] = [
		{"id": f"h{number}", "title": f"Ancienne {number}", "session": f"s{number}", "cwd": "C:/projects/site", "updated": number}
		for number in range(20)
	]
	hub.on_message(decoded({"kind": "conversations", "conversations": entries}))
	others = [entry.title for entry in hub.others()]
	assert others[:2] == ["Ancienne 19", "Ancienne 18"]
	listing = full_listing(core.registry, others)
	assert listing.startswith("21 conversations: 1 here, 20 on the hub.")
	assert "2. Ancienne 19" in listing
	assert listing.endswith("And 5 more.")

	index = pick("3", others, offset=len(core.registry.conversations))
	assert index is not None
	taken = hub.take(hub.others()[index])
	assert (taken.id, taken.session, taken.cwd) == ("h18", "s18", "C:/projects/site")
	assert len(hub.others()) == 19


def test_spoken_to_in_a_conversation_the_server_holds_the_pc_resumes_the_hubs_copy_when_it_holds_more(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path,
) -> None:
	hub, core, _sent = bridge
	conversation = core.registry.adopt("c1", "Le site", "s1", "")
	live = core.sessions["c1"] = FakeSession(conversation)
	live.account, live.occupied = Account("test", config=tmp_path / "account"), False
	own = tmp_path / "account" / "projects" / "C--site" / "s1.jsonl"
	own.parent.mkdir(parents=True)
	own.write_bytes(b'{"type":"user"}\n')
	# Counted as sent at the PC's last connection, though the hub drops the pieces of a conversation the PC does not hold
	list(hub.link.copier.pieces("c1", own))
	ahead = b'{"type":"user"}\n{"type":"assistant"}\n'
	data = base64.b64encode(ahead).decode()
	piece = to_runner.Copy(conversation="c1", session="s1", cwd="", file="s1.jsonl", offset=0, size=len(ahead), data=data)
	hub.link.mirror.write("hub", piece)
	hub.on_message(decoded({"kind": "conversation", "id": "c1", "title": "Le site", "runner": "server"}))

	hub.take_back(conversation)
	# The loop runs what the bridge posted it before what comes after
	asyncio.run_coroutine_threadsafe(asyncio.sleep(0), hub.link.loop).result(WAIT_S)
	assert own.read_bytes() == ahead
	assert "c1" not in core.sessions
	assert [sent.offset for sent in copied(hub.link.copier.pieces("c1", own))] == [0]


def test_a_request_said_during_a_turn_waits_for_its_next_step_and_the_phone_may_cancel_it(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	hub.hold(conversation, "Oublie.")
	hub.hold(conversation, "Et la couverture ?")
	assert sent[-1] == {
		"kind": "event", "conversation": conversation.id, "event": {"kind": "waiting", "text": "Et la couverture ?", "key": 2},
	}
	hub.on_message(decoded({"kind": "unqueue", "conversation": conversation.id, "key": 1}))
	assert core.session_of(conversation).sent == []  # type: ignore[attr-defined]

	hub.on_hook(conversation, hook("PreToolUse", tool_name="Bash", tool_input={}))
	assert core.sessions[conversation.id].sent == ["Et la couverture ?"]
	hub.on_hook(conversation, hook("Stop", last_assistant_message="Fait."))
	assert core.sessions[conversation.id].sent == ["Et la couverture ?"]


def test_a_command_left_to_run_from_the_phone_goes_to_the_background_of_her_session_and_of_no_other(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, _sent = bridge
	session: FakeSession = core.session_of(core.registry.current())  # type: ignore[assignment]
	hub.on_message(decoded({"kind": "background", "conversation": session.conversation.id}))
	hub.on_message(decoded({"kind": "background", "conversation": "never-run"}))
	assert session.backgrounded == 1
	assert "never-run" not in core.sessions


def test_a_turn_stopped_on_the_phone_stops_her_session_and_drops_what_was_held(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	core.session_of(conversation)
	hub.hold(conversation, "Et ensuite ?")
	hub.on_message(decoded({"kind": "stop", "conversation": conversation.id}))
	assert core.sessions[conversation.id].stopped == 1
	hub.on_hook(conversation, hook("PreToolUse", tool_name="Bash", tool_input={}))
	assert core.sessions[conversation.id].sent == []

	hub.on_stopped(conversation)
	assert sent[-1] == {"kind": "event", "conversation": conversation.id, "event": {"kind": "failed", "text": "Stopped."}}


def test_a_compaction_asked_from_the_phone_sends_what_waited_and_is_not_told_again_as_a_prompt(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, _sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "title": "Courses", "text": "/compact stp"}))
	conversation = core.registry.get("phone-1")
	assert conversation
	hub.hold(conversation, "Et ensuite ?")
	hub.on_hook(conversation, hook("PreCompact", trigger="manual", custom_instructions="stp"))
	assert core.sessions["phone-1"].sent == ["/compact stp"]

	assert hub.on_hook(conversation, hook("PostCompact", trigger="manual", compact_summary="Résumé")) is False
	assert core.sessions["phone-1"].sent == ["/compact stp", "Et ensuite ?"]
	assert hub.from_hub["phone-1"] == []


def test_a_stop_from_the_phone_on_a_turn_already_over_ends_it_on_the_hub(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	told = {"kind": "event", "conversation": conversation.id, "event": {"kind": "failed", "text": "Stopped."}}
	core.sessions[conversation.id] = FakeSession(conversation)
	core.sessions[conversation.id].occupied = False
	hub.on_message(decoded({"kind": "stop", "conversation": conversation.id}))
	assert core.sessions.pop(conversation.id).stopped == 0
	assert sent[-1] == told

	# No Claude Code is started for one that has none
	sent.clear()
	hub.on_message(decoded({"kind": "stop", "conversation": conversation.id}))
	assert (sent, core.sessions) == ([told], {})


def test_a_session_lost_mid_turn_ends_it_on_the_hub_and_drops_what_was_held(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "title": "Courses", "text": "Ajoute du lait."}))
	session = core.sessions["phone-1"]
	hub.hold(session.conversation, "Et du pain.")
	hub.on_lost(session.conversation)
	assert sent[-1] == {"kind": "event", "conversation": "phone-1", "event": {"kind": "died"}}
	hub.on_hook(session.conversation, hook("PreToolUse", tool_name="Bash", tool_input={}))
	assert session.sent == ["Ajoute du lait."]


def test_a_child_session_is_told_to_the_hub_again_once_reconnected_but_never_offered_to_her_voice(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, _core, sent = bridge
	events = [{"kind": "prompt", "text": "Range la mémoire."}]
	hub.on_child(to_core.Child(id="ab12", name="Rêve", state="running", session="s1", cwd="D:/home", events=events))
	told: JsonDict = {
		"kind": "child", "conversation": "child-ab12", "title": "Rêve", "state": "running",
		"session": "s1", "cwd": "D:/home", "start": 0, "events": events, "model": "", "effort": "", "asked": None,
	}
	assert sent[-1] == told
	# Only the steps it gained go to the hub, even when her face starts again and tells them all
	said = [{"kind": "said", "text": "Je range."}]
	hub.on_child(to_core.Child(id="ab12", name="Rêve", state="running", session="s1", cwd="D:/home", start=1, events=said))
	assert sent[-1] == {**told, "start": 1, "events": said}
	hub.on_child(to_core.Child(id="ab12", name="Rêve", state="running"))
	hub.on_child(to_core.Child(id="ab12", name="Rêve", state="running", session="s1", cwd="D:/home", events=events + said))
	assert sent[-1] == {**told, "start": 2, "events": []}
	# Once reconnected, those the hub says it lacks, all of them for one that says nothing
	hub.on_message(decoded({"kind": "copies", "held": {}, "steps": {"child-ab12": digests(events)}}))
	assert sent[-1] == {**told, "start": 1, "events": said}
	hub.on_message(decoded({"kind": "copies", "held": {}}))
	assert sent[-1] == {**told, "events": events + said}

	hub.on_message(decoded({"kind": "conversation", "id": "child-ab12", "title": "Rêve", "child": "running", "updated": 1}))
	assert hub.others() == []
	hub.on_message(decoded({"kind": "deleted", "conversation": "child-ab12"}))
	sent.clear()
	hub.on_message(decoded({"kind": "copies", "held": {}}))
	assert sent == []


def test_a_copy_s_piece_sent_as_the_hub_closes_the_connection_is_told_as_not_sent(tmp_path: Path) -> None:
	class ClosedHub:
		async def send(self, message: str) -> None:
			raise ConnectionClosedError(None, None)

	link = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path)
	link.socket = ClosedHub()
	assert not link.send_now(to_hub.Uncopy(conversation="c1"))


def test_a_child_session_full_of_pictures_reaches_the_hub_in_messages_it_accepts(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, _core, sent = bridge
	picture = {"type": "image/png", "data": "A" * (MESSAGE_BYTES // 20)}
	events = [{"kind": "result", "use": str(number), "failed": False, "text": "", "images": [picture]} for number in range(30)]
	hub.on_child(to_core.Child(id="ab12", name="Emotes", state="running", session="s1", cwd="D:/home", events=events[:25]))
	hub.on_child(to_core.Child(id="ab12", name="Emotes", state="running", session="s1", cwd="D:/home", start=25, events=events[25:]))
	first = sent.copy()
	sent.clear()
	hub.on_message(decoded({"kind": "copies", "held": {}}))

	for told in (first, sent):
		assert max(len(json.dumps(message)) for message in told) < MESSAGE_BYTES
		assert [event for message in told for event in message["events"]] == events
		assert [message["start"] for message in told] == [
			sum(len(before["events"]) for before in told[:number]) for number in range(len(told))
		]


def test_the_pc_sends_the_hub_its_tool_matrix_and_its_name_and_face_as_it_connects_and_sets_a_switch_the_phone_flips(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	link_bridge, core, sent = bridge
	link_bridge.adopt_all()
	assert {"kind": "matrix", "revision": 0, "off": [], "themes": [], "remote": []} in sent
	assert {"kind": "appearance", "name": "Ana", "skin": "plain", "face": "data:image/png;base64,AAAA"} in sent
	link_bridge.on_message(decoded({"kind": "matrix_set", "path": "minecraft", "on": False, "revision": 0}))
	assert core.switches == [("minecraft", False)]
	link_bridge.tell_matrix()
	assert sent[-1] == {"kind": "matrix", "revision": 1, "off": ["minecraft"], "themes": [], "remote": []}


def test_the_pc_tells_the_hub_its_claude_accounts_as_it_connects_and_starts_new_conversations_on_the_one_picked(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	link_bridge, core, sent = bridge
	link_bridge.adopt_all()
	accounts = next(entry for entry in sent if entry["kind"] == "accounts")
	assert accounts["names"] == ["perso", "pro", "openai"]
	assert accounts["models"] == {"openai": ["gpt-6.3-astra"]}
	link_bridge.on_message(decoded({"kind": "prefer", "account": "pro"}))
	assert core.pool.preferred == "pro"


def test_the_hub_learns_as_the_pc_connects_which_account_holds_the_conversation_of_her_voice(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	link_bridge, core, sent = bridge
	conversation = core.registry.adopt("c1", "Title", "s1", "")
	conversation.account = "pro"
	core.registry.focus(conversation)
	link_bridge.adopt_all()
	assert [entry["event"] for entry in sent if "event" in entry] == [{"kind": "session", "session": "s1", "account": "pro"}]


def test_each_claude_account_tells_the_hub_the_limits_of_its_own_login_and_one_with_a_token_alone_tells_none(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	def usage(_flags: int, *, env: dict[str, str]) -> panels.PlanUsage:
		used = panels.Limit(7 if env.get(CONFIG_VAR) == str(tmp_path / "second") else 40)
		return panels.PlanUsage(used, used)

	told: list[tuple[str, float]] = []

	def tell(_conversation: str, event: to_hub.Limits) -> None:
		told.append((event.account, event.used["five_hour"]))

	monkeypatch.delenv(CONFIG_VAR, raising=False)
	monkeypatch.setattr(panels, "plan_usage", usage)
	link = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path)
	monkeypatch.setattr(link, "tell", tell)

	accounts = [Account("first"), Account("second", tmp_path / "second"), Account("keyed", token=tmp_path / "token")]
	link.refresh_limits(Pool(accounts))
	for thread in threading.enumerate():
		if thread.name == "limits":
			thread.join(timeout=WAIT_S)
	assert sorted(told) == [("first", 0.4), ("second", 0.07)]


def test_the_limits_asked_again_while_they_are_read_start_no_second_reading(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	started: list[int] = []
	answered = threading.Event()

	def usage(flags: int, **_: object) -> None:
		started.append(flags)
		answered.wait(WAIT_S)

	monkeypatch.setattr(panels, "plan_usage", usage)
	link, pool = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), Pool([Account("first")])
	link.refresh_limits(pool)
	link.refresh_limits(pool)
	answered.set()
	link.limits["first"].join(WAIT_S)
	assert len(started) == 1

	link.refresh_limits(pool)
	link.limits["first"].join(WAIT_S)
	assert len(started) == 2


def test_the_pc_tells_the_hub_what_its_agents_used_as_it_connects_and_whenever_one_stops(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
	link_bridge, _core, sent = bridge
	monkeypatch.setattr(usage_log, "USAGE_LOG", tmp_path / "usage.jsonl")
	line: JsonDict = {
		"time": "2026-12-05T10:00:00", "agent": "a1", "description": "Review", "session": "s1", "model": "claude-opus-5-5", "turns": 3,
		"peak_context": 900, "input_tokens": 5, "cache_read_input_tokens": 100, "cache_creation_input_tokens": 20, "output_tokens": 7,
	}
	usage_log.USAGE_LOG.write_text(json.dumps(line) + "\n" + json.dumps(line | {"turns": 4}) + "\n", encoding="utf-8")
	link_bridge.adopt_all()
	told = next(message for message in sent if message["kind"] == "agents")
	assert [(row["agent"], row["turns"], row["cache_read"], row["output"]) for row in told["agents"]] == [("a1", 4, 100, 7)]
	with usage_log.USAGE_LOG.open("a", encoding="utf-8") as log:
		log.write(json.dumps(line | {"agent": "a2"}) + "\n")
	link_bridge.tell_agent_usage()
	assert [row["agent"] for row in sent[-1]["agents"]] == ["a1", "a2"]


def events_of(sent: list[JsonDict]) -> list[tuple[str, str]]:
	""" The conversation and the kind of each event among the messages sent to the hub. """
	return [(message["conversation"], message["event"]["kind"]) for message in sent if message["kind"] == "event"]

