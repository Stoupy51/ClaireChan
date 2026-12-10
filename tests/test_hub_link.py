""" The PC app's core as the hub's runner: the phone's prompts run in her sessions, and her conversations show on the hub. """
# Imports
import asyncio
import base64
import json
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

import msgspec
import pytest
import recording
from claude_hooks import event
from hub_clients import copied, decoded
from PySide6.QtCore import QObject
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually, eventually_async

from clairechan.app.hub_link import bridge as bridge_module, link as link_module, turns
from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.app.permissions import OpenRequest, Permissions
from clairechan.app.sessions import prompt as prompt_module
from clairechan.app.sessions.session import Session
from clairechan.claude_code import hooks, transcripts, usage
from clairechan.claude_code.panels import Limit, PlanUsage
from clairechan.conversations import usage_log
from clairechan.conversations.accounts import Account
from clairechan.conversations.registry import Conversation, Registry, full_listing, pick
from clairechan.hub_protocol import events as agent_events, to_hub, to_runner
from clairechan.link import to_core, to_face
from clairechan.voice.correction import Corrector

# Constants
PICTURE: JsonDict = {"type": "image/png", "data": "iVBO"}


# Classes
class FakeSession(QObject):
	""" Stands in for a session, keeping the prompts it is sent. """

	def __init__(self, conversation: Conversation) -> None:
		super().__init__()
		self.conversation = conversation
		self.account = Account("test", config=Path("no-config"))
		self.model = "claude-opus-5-5"
		self.context = 0
		self.sent: list[str] = []
		self.answers: list[tuple[str, bool | None]] = []
		self.occupied = True
		self.stopped = 0
		self.terminal = False
		self.measured = 0
		self.choice = conversation.choice

	def send(self, prompt: str, images: object = ()) -> None:
		self.sent.append(prompt)

	def answer(self, request: str, _tool_input: JsonDict, allowed: bool | None) -> None:
		self.answers.append((request, allowed))

	def stop(self) -> None:
		self.stopped += 1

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
		self.sessions: dict[str, FakeSession] = {}
		self.permissions = Permissions(registry, None)
		self.listener = FakeEars()

	def session_of(self, conversation: Conversation) -> Session:
		return self.sessions.setdefault(conversation.id, FakeSession(conversation))  # type: ignore[return-value]

	def forget(self, conversation_id: str) -> None:
		self.registry.remove(conversation_id)

	def drop(self, session: Session) -> None:
		del self.sessions[session.conversation.id]

	def listen_to(self, conversation: Conversation) -> None:
		self.registry.focus(conversation)

	def detach(self) -> None:
		self.registry.detach()

	def matrix_tree(self) -> JsonDict:
		return {"revision": len(self.switches), "off": [path for path, on in self.switches if not on], "themes": []}

	def set_switch(self, path: str, on: bool) -> None:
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
	core =FakeCore(Registry(tmp_path / "conversations.json", tmp_path / "session_id"))
	yield HubBridge(link, core), core, sent  # type: ignore[arg-type]
	# Where a turn ended goes to the hub once a thread read it and the Qt thread applied it: the test waits for both,
	# so that the recording of what was sent holds it on a fast machine and a slow one alike
	join_turns()
	app.processEvents()


def join_turns() -> None:
	""" Waits for the threads that read what a turn left. """
	for thread in threading.enumerate():
		if thread.name == "turn":
			thread.join(timeout=10)


def test_the_pc_answers_where_the_items_dropped_into_the_hubs_page_lie_without_the_qt_thread(
	app: QApplication, monkeypatch: pytest.MonkeyPatch,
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
	assert relayed == []


def test_what_ended_while_the_hub_was_out_of_reach_reaches_it_in_order_once_it_is_back(
	app: QApplication, tmp_path: Path,
) -> None:
	class Socket:
		def __init__(self) -> None:
			self.sent: list[JsonDict] = []

		async def send(self, message: str) -> None:
			self.sent.append(json.loads(message))

	link, socket = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), Socket()
	link.tell("c1", to_hub.Reply(text="Done."))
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
	wait_for_place(sent)
	assert sent == [
		{"kind": "event", "conversation": "phone-1", "event": {"kind": "reply", "text": "C'est noté."}},
		{"kind": "event", "conversation": "phone-1", "event": {
			"kind": "place", "cwd": "", "branch": "", "model": "claude-opus-5-5", "effort": "",
		}},
	]


def test_a_model_picked_on_the_hub_starts_her_session_again_once_it_runs_nothing(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path,
) -> None:
	hub, core, _sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "text": "Salut."}))
	first = core.sessions["phone-1"]
	picked: JsonDict = {"kind": "model", "conversation": "phone-1", "model": "haiku", "effort": "low"}

	hub.on_message(decoded(picked))
	assert core.sessions["phone-1"] is first
	first.occupied = False
	hub.on_message(decoded({**picked, "kind": "prompt", "text": "Encore."}))
	second = core.sessions["phone-1"]
	assert second is not first
	assert second.choice.options("opus") == ["--model", "haiku", "--effort", "low"]
	assert (first.sent, second.sent) == (["Salut."], ["Encore."])

	kept = Registry(tmp_path / "conversations.json", tmp_path / "session_id").get("phone-1")
	assert kept and (kept.model, kept.effort) == ("haiku", "low")


def test_a_picture_sent_to_a_sister_session_is_saved_as_a_file_its_message_names(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	hub, _core, _sent = bridge
	told: list[msgspec.Struct] = []

	def send(message: msgspec.Struct) -> None:
		told.append(message)

	monkeypatch.setattr(bridge_module.PEER, "send", send)
	monkeypatch.setattr(prompt_module, "CAPTURES", tmp_path)
	picture = {"type": "image/png", "data": "iVBO"}
	hub.on_message(decoded({"kind": "child_prompt", "conversation": "child-ab12", "text": "Regarde.", "images": [picture]}))
	saved = next(tmp_path.glob("pasted-*.png"))
	assert saved.read_bytes() == base64.b64decode("iVBO")
	assert told == [to_face.TellChild(id="ab12", text=f"Regarde. (pictures: {saved})")]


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
	wait_for_place(sent)
	sent.clear()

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


def test_a_turn_that_ends_in_a_repository_tells_the_hub_its_folder_and_branch(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path,
) -> None:
	hub, core, sent = bridge
	subprocess.run(["git", "init", "-q", "-b", "feat/menu", str(tmp_path)], check=True)
	hub.on_hook(core.registry.current(), hook("Stop", cwd=str(tmp_path), last_assistant_message="Fait."))
	assert {"cwd": tmp_path.as_posix(), "branch": "feat/menu"}.items() <= wait_for_place(sent).items()


def steps(sent: list[JsonDict], kind: str) -> list[JsonDict]:
	""" What the bridge told of its conversations, of one `kind`, each step with the conversation it is about. """
	return [
		{"conversation": message["conversation"], **message["event"]}
		for message in sent if message["kind"] == "event" and message["event"]["kind"] == kind
	]


def wait_for_place(sent: list[JsonDict]) -> JsonDict:
	""" The place the bridge tells from its thread, once told. """
	return eventually(lambda: steps(sent, "place"), "the bridge to tell a place")[-1]


def test_her_session_tells_what_fills_its_context_after_each_reply_and_when_the_phone_asks(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, _sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "title": "Courses", "text": "Ajoute du lait."}))
	conversation = core.registry.get("phone-1")
	assert conversation
	hub.on_hook(conversation, hook("Stop", last_assistant_message="C'est noté."))
	assert core.sessions["phone-1"].measured == 1
	hub.on_message(decoded({"kind": "context", "conversation": "phone-1"}))
	assert core.sessions["phone-1"].measured == 2

	hub.on_message(decoded({"kind": "context", "conversation": "never-run"}))
	assert core.sessions["phone-1"].measured == 2
	assert "never-run" not in core.sessions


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


def test_her_tool_calls_reach_the_hub_with_the_pictures_they_returned_and_the_error_of_those_that_failed(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	shot = [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "iVBO"}}]
	call: dict[str, object] = {"tool_name": "mcp__clairechan__screenshot", "tool_input": {}, "tool_use_id": "t1"}
	hub.on_hook(conversation, hook("PreToolUse", **call))
	hub.on_hook(conversation, hook("PostToolUse", **call, tool_response=shot))
	hub.on_hook(conversation, hook("PostToolUse", tool_name="Read", tool_input={}, tool_use_id="t2", tool_response={"type": "text"}))
	hub.on_hook(conversation, hook("PostToolUseFailure", tool_name="Bash", tool_use_id="t3", error="Exit code 1"))
	assert [message["event"] for message in sent] == [
		{"kind": "tool", "tool": "mcp__clairechan__screenshot", "input": {}, "use": "t1"},
		{"kind": "result", "use": "t1", "failed": False, "text": "", "images": [{"type": "image/png", "data": "iVBO"}]},
		{"kind": "result", "use": "t3", "failed": True, "text": "Exit code 1", "images": []},
	]


def test_what_she_says_between_tool_calls_reaches_the_hub_once_each_message_is_written(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	hub.on_hook(conversation, hook("MessageDisplay", message_id="m1", delta="Je regarde ", final=False))
	hub.on_hook(conversation, hook("MessageDisplay", message_id="m1", delta="le code.", final=True))
	assert [(message["event"]["kind"], message["event"]["text"]) for message in sent] == [("said", "Je regarde le code.")]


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


def test_a_permission_request_that_expired_is_told_to_the_hub(bridge: tuple[HubBridge, FakeCore, list[JsonDict]]) -> None:
	hub, core, sent = bridge
	hub.on_expired(core.registry.current(), "r1")
	assert steps(sent, "expired") == [{"conversation": core.registry.current().id, "kind": "expired", "request": "r1"}]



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
	hub.on_message(decoded({"kind": "conversations", "conversations": [{"id": "h1", "title": "Le site", "session": "s1", "cwd": ""}]}))
	hub.on_message(decoded({"kind": "focus", "conversation": "h1"}))
	assert core.registry.focused == "h1"
	hub.on_message(decoded({"kind": "focus", "conversation": "unknown"}))
	assert core.registry.focused == "h1"


def test_the_hub_is_told_which_conversation_her_voice_talks_to(bridge: tuple[HubBridge, FakeCore, list[JsonDict]]) -> None:
	hub, core, sent = bridge
	core.registry.current().title = "Le projet"
	hub.adopt_all()
	assert sent[-1] == {"kind": "focus", "conversation": core.registry.focused}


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

	# The test plays the link's thread, which runs what the bridge posts it
	hub.link.loop = loop = asyncio.new_event_loop()
	hub.take_back(conversation)
	loop.run_until_complete(asyncio.sleep(0))
	loop.close()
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


def test_a_turn_stopped_on_the_phone_stops_her_session_and_drops_what_was_held(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	hub.hold(conversation, "Et ensuite ?")
	hub.on_message(decoded({"kind": "stop", "conversation": conversation.id}))
	assert core.sessions[conversation.id].stopped == 1
	hub.on_hook(conversation, hook("PreToolUse", tool_name="Bash", tool_input={}))
	assert core.sessions[conversation.id].sent == []

	hub.on_stopped(conversation)
	assert sent[-1] == {"kind": "event", "conversation": conversation.id, "event": {"kind": "failed", "text": "Stopped."}}


def test_a_compaction_asked_from_the_phone_ends_its_turn_there_and_sends_what_waited(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "title": "Courses", "text": "/compact stp"}))
	conversation = core.registry.get("phone-1")
	assert conversation
	hub.hold(conversation, "Et ensuite ?")
	hub.on_hook(conversation, hook("PreCompact", trigger="manual", custom_instructions="stp"))
	assert core.sessions["phone-1"].sent == ["/compact stp"]

	assert hub.on_hook(conversation, hook("PostCompact", trigger="manual", compact_summary="Résumé")) is False
	assert sent[-1] == {"kind": "event", "conversation": "phone-1", "event": {"kind": "reply", "text": "Conversation compacted."}}
	assert core.sessions["phone-1"].sent == ["/compact stp", "Et ensuite ?"]
	assert hub.from_hub["phone-1"] == []


def test_a_stop_from_the_phone_on_a_turn_already_over_ends_it_on_the_hub(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	conversation = core.registry.current()
	core.sessions[conversation.id] = FakeSession(conversation)
	core.sessions[conversation.id].occupied = False
	hub.on_message(decoded({"kind": "stop", "conversation": conversation.id}))
	assert core.sessions[conversation.id].stopped == 0
	assert sent[-1] == {"kind": "event", "conversation": conversation.id, "event": {"kind": "failed", "text": "Stopped."}}


def test_a_turn_tells_the_hub_what_it_used_and_a_session_lost_mid_turn_ends_it_there(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, core, sent = bridge
	hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "title": "Courses", "text": "Ajoute du lait."}))
	session = core.sessions["phone-1"]
	session.context = 9503
	hub.on_spent(session, usage.Spent(3, 40, 9000, 500, 0.02, 1500, 2))  # type: ignore[arg-type]
	assert sent[-1] == {"kind": "event", "conversation": "phone-1", "event": {
		"kind": "usage", "input": 3, "output": 40, "cache_read": 9000, "cache_write": 500, "cost": 0.02, "duration_ms": 1500,
		"steps": 2, "context": 9503, "model": "claude-opus-5-5", "account": "test",
	}}

	hub.hold(session.conversation, "Et du pain.")
	hub.on_lost(session.conversation)
	assert sent[-1] == {"kind": "event", "conversation": "phone-1", "event": {"kind": "died"}}
	hub.on_hook(session.conversation, hook("PreToolUse", tool_name="Bash", tool_input={}))
	assert session.sent == ["Ajoute du lait."]


def full_week(_flags: int) -> PlanUsage:
	return PlanUsage(Limit(40, ""), Limit(100, ""))


def test_a_remote_control_turn_tells_the_hub_what_it_used_from_the_end_of_its_transcript_and_the_limits(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	hub, core, sent = bridge
	monkeypatch.setattr(transcripts, "TAIL_BYTES", 50)
	monkeypatch.setattr(turns.panels, "plan_usage", full_week)
	conversation = core.registry.current()
	session = core.sessions.setdefault(conversation.id, FakeSession(conversation))
	session.terminal, session.account = True, Account("default")
	usage = {"input_tokens": 3, "cache_read_input_tokens": 9000, "cache_creation_input_tokens": 500, "output_tokens": 40}
	rows: list[JsonDict] = [
		{"type": "user", "message": {"content": "Avant"}},
		{"type": "assistant", "message": {"id": "m0", "model": "claude-opus-5-5", "usage": usage, "content": []}},
		{"type": "user", "message": {"content": "Bonjour"}},
		{"type": "assistant", "message": {"id": "m1", "model": "claude-haiku-5-5", "usage": usage, "content": []}},
		{"type": "system", "subtype": "turn_duration", "durationMs": 1500},
	]
	transcript = tmp_path / "c1.jsonl"
	transcript.write_text("\n".join(json.dumps(row) for row in rows), encoding="utf-8")
	hub.on_hook(conversation, hook("Stop", last_assistant_message="Salut", transcript_path=str(transcript)))
	join_turns()
	assert (session.model, session.context, steps(sent, "usage")) == ("claude-opus-5-5", 0, [])

	eventually(lambda: steps(sent, "limits"), "the bridge to tell the limits")
	used = steps(sent, "usage")[0]
	assert (used["cache_read"], used["steps"], used["context"], used["model"]) == (9000, 1, 9503, "claude-haiku-5-5")
	assert sent[-1] == {"kind": "event", "conversation": conversation.id, "event": {
		"kind": "limits", "used": {"five_hour": 0.4, "seven_day": 1.0}, "allowed": False, "account": "default",
	}}


def test_a_child_session_is_told_to_the_hub_again_once_reconnected_but_never_offered_to_her_voice(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	hub, _core, sent = bridge
	events = [{"kind": "prompt", "text": "Range la mémoire."}]
	hub.on_child(to_core.Child(id="ab12", name="Rêve", state="running", session="s1", cwd="D:/home", events=events))
	told: JsonDict = {
		"kind": "child", "conversation": "child-ab12", "title": "Rêve", "state": "running",
		"session": "s1", "cwd": "D:/home", "start": 0, "events": events,
	}
	assert sent[-1] == told
	# Only the steps it gained go to the hub, all of them once reconnected
	said = [{"kind": "said", "text": "Je range."}]
	hub.on_child(to_core.Child(id="ab12", name="Rêve", state="running", session="s1", cwd="D:/home", start=1, events=said))
	assert sent[-1] == {**told, "start": 1, "events": said}
	sent.clear()
	hub.adopt_all()
	assert {**told, "events": events + said} in sent

	hub.on_message(decoded({"kind": "conversation", "id": "child-ab12", "title": "Rêve", "child": "running", "updated": 1}))
	assert hub.others() == []
	hub.on_message(decoded({"kind": "deleted", "conversation": "child-ab12"}))
	sent.clear()
	hub.adopt_all()
	assert all(message["kind"] != "child" for message in sent)


def test_the_pc_sends_the_hub_its_tool_matrix_and_its_name_and_face_as_it_connects_and_sets_a_switch_the_phone_flips(
	bridge: tuple[HubBridge, FakeCore, list[JsonDict]],
) -> None:
	link_bridge, core, sent = bridge
	link_bridge.adopt_all()
	assert {"kind": "matrix", "revision": 0, "off": [], "themes": []} in sent
	assert {"kind": "appearance", "name": "Ana", "skin": "plain", "face": "data:image/png;base64,AAAA"} in sent
	link_bridge.on_message(decoded({"kind": "matrix_set", "path": "minecraft", "on": False, "revision": 0}))
	assert core.switches == [("minecraft", False)]
	link_bridge.tell_matrix()
	assert sent[-1] == {"kind": "matrix", "revision": 1, "off": ["minecraft"], "themes": []}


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

