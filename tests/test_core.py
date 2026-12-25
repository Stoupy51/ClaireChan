""" Her core, which routes the events of her conversations and switches their account, on sessions that play their part. """
# Imports
import sys
import time
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from claude_hooks import event
from hub_clients import decoded
from pc_core import FakeSession, Peer, Stub, fake, started_core
from PySide6.QtWidgets import QApplication
from waiting import eventually

import clairechan.app.core as app_module
import clairechan.engines.codex_process as codex_module
from clairechan import matrix
from clairechan.app import spoken_conversations
from clairechan.app.hub_link.bridge import HubBridge
from clairechan.app.hub_link.link import HubLink
from clairechan.app.sessions import session
from clairechan.claude_code import hooks, mcp_servers, stream
from clairechan.claude_code.thinking import Thought
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.registry import Conversation, Registry
from clairechan.face import actions
from clairechan.hub_protocol import to_hub
from clairechan.link import to_core, to_face


# Functions
@pytest.fixture
def core(app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> tuple[app_module.Core, Peer]:
	return started_core(tmp_path, monkeypatch)


def test_her_face_follows_the_conversation_her_voice_talks_to_and_hears_when_another_ends(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	first = core_.registry.current()
	core_.type("Range le projet, puis lance les tests.")
	assert first.title == "Range le projet, puis lance les tests"
	assert fake(core_.sessions[first.id]).sent == ["Range le projet, puis lance les tests."]

	assert spoken_conversations.answer(core_, "new", "la météo") == "New conversation: la météo."
	assert peer.sent[-1] == to_face.Focus(busy=False)
	core_.on_hook(first.id, event("Stop", session_id="s1", last_assistant_message="Les tests passent."))
	assert peer.sent[-1] == to_face.Background(title=first.title, reply="Les tests passent.", failed=False)
	assert first.session == "s1"

	core_.on_hook(core_.registry.focused, event("UserPromptSubmit", session_id="s2", prompt="Quel temps ?"))
	assert peer.kinds()[-1] is to_face.Hook
	assert spoken_conversations.answer(core_, "switch", "le projet") == f"Back to {first.title}."
	assert core_.registry.current() is first


def test_handing_off_long_work_follows_the_assistant_badge_without_interrupting_a_turn(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	core_.type("Continue.")
	first = core_.focused()
	other = core_.registry.adopt("project", "Bunpro")
	assert first.hand_off and not core_.session_of(other).hand_off

	core_.listen_to(other)
	assert core_.focused().hand_off
	assert core_.session_of(first.conversation) is first
	core_.on_hook(first.conversation.id, event("Stop", last_assistant_message="Done."))
	assert not core_.session_of(first.conversation).hand_off

	core_.detach()
	assert not core_.focused().hand_off
	assert not core_.session_of(other).hand_off


def test_a_model_picked_during_a_turn_starts_her_session_again_on_the_next_prompt(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	conversation = core_.registry.current()
	core_.type("Salut.")
	first = fake(core_.sessions[conversation.id])
	first.busy, first.taking = True, False
	conversation.model, conversation.effort = "haiku", "low"
	assert core_.session_of(conversation) is first

	first.busy = False
	core_.type("Encore.")
	second = fake(core_.sessions[conversation.id])
	assert second is not first
	assert first.closed
	assert (second.choice.model, second.choice.effort, second.sent) == ("haiku", "low", ["Encore."])


def test_a_clear_closes_the_session_and_the_next_one_starts_from_the_new_id(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	conversation = core_.registry.current()
	core_.type("Salut.")
	first = fake(core_.sessions[conversation.id])
	core_.clear(conversation.id, "fresh")
	assert (first.closed, conversation.session) == (True, "fresh")
	core_.type("Encore.")
	assert fake(core_.sessions[conversation.id]).sent == ["Encore."]


def test_a_new_conversation_starts_on_the_account_picked_on_the_hub_and_a_started_one_stays_on_its_own(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, _peer = core
	core_.pool = Pool([Account("perso"), Account("pro")])
	core_.pool.preferred = "pro"
	started = core_.registry.add("Le site")
	started.account, started.session = "perso", "s1"
	fresh = core_.registry.add("La météo")

	assert (core_.session_of(fresh).account.name, core_.session_of(started).account.name) == ("pro", "perso")


def test_a_piece_of_text_that_arrives_after_the_stop_of_its_turn_reaches_neither_her_face_nor_the_hub(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	told: list[str] = []

	def on_hook(_conversation: Conversation, hook: hooks.Event) -> bool:
		told.append(type(hook).__name__)
		return False

	core_.hub = SimpleNamespace(on_hook=on_hook, on_session=lambda _conversation: None)  # type: ignore[assignment]
	core_.listener.corrector = SimpleNamespace(remember=lambda *_arguments: None)  # type: ignore[attr-defined]
	focused = core_.registry.focused
	piece = event("MessageDisplay", message_id="m1", delta="Les tests passent.", final=True)
	core_.on_hook(focused, event("UserPromptSubmit", prompt="Lance les tests."))
	core_.on_hook(focused, piece)
	core_.on_hook(focused, event("Stop", last_assistant_message="Les tests passent."))
	core_.on_hook(focused, piece)
	assert told == ["UserPromptSubmit", "MessageDisplay", "Stop"]
	assert peer.kinds().count(to_face.Hook) == 3


def test_the_code_changed_is_reloaded_only_once_no_conversation_runs_a_turn(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	working = core_.registry.current()
	core_.type("Lance les tests.")
	spoken_conversations.answer(core_, "new", "la météo")
	face = core_.face
	assert isinstance(face, Stub)
	core_.on_message(to_core.Free())
	assert face.applied == 0
	core_.on_hook(working.id, event("UserPromptSubmit", session_id="s1", prompt="Lance les tests."))
	core_.on_message(to_core.Free())
	assert face.applied == 0
	core_.on_hook(working.id, event("Stop", session_id="s1", last_assistant_message="Les tests passent."))
	assert face.applied == 1


def test_a_stuck_session_shows_its_screen_on_her_face_or_in_the_thread_of_a_conversation_she_does_not_show(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, peer = core
	told: list[tuple[str, to_hub.Happened]] = []

	def tell(conversation: str, happened: to_hub.Happened) -> None:
		told.append((conversation, happened))

	first = core_.focused()
	spoken_conversations.answer(core_, "new", "la météo")
	core_.hub = SimpleNamespace(link=SimpleNamespace(tell=tell))  # type: ignore[assignment]
	core_.on_stuck(core_.focused(), "Copy this session?")
	assert peer.sent[-1] == to_face.SessionStuck(screen="Copy this session?")
	assert not told

	# No screen shows the other conversation: its thread on the hub does, and its turn ends there
	core_.on_stuck(first, "Copy this session?")
	said = to_hub.Said(text="Claude Code did not take this message. Its screen shows:\n\n```\nCopy this session?\n```")
	assert told == [(first.conversation.id, said)]
	assert fake(first).stops == 1


def test_stopping_a_headless_conversation_interrupts_its_turn(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	first = core_.focused()
	spoken_conversations.answer(core_, "new", "la météo")
	second = core_.focused()
	core_.on_message(to_core.Interrupt())
	assert (fake(first).stops, fake(second).stops) == (0, 1)


def test_a_conversation_left_aside_closes_after_a_while_without_a_turn(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	left = core_.focused()
	core_.pool.accounts.append(Account("plus", engine="codex"))
	app_module.desktop.start_sessions(core_)
	codex, = (s for s in core_.sessions.values() if s.account.engine == "codex")
	assert core_.focused() is left
	spoken_conversations.answer(core_, "new", "la météo")
	core_.close_idle()
	assert not fake(left).closed
	left.active_at = codex.active_at = time.monotonic() - app_module.IDLE_CLOSE_S - 1
	core_.close_idle()
	assert fake(left).closed and not fake(codex).closed


def test_a_conversation_whose_account_hits_its_limits_goes_on_with_another(core: tuple[app_module.Core, Peer], tmp_path: Path) -> None:
	core_, peer = core
	conversation = core_.registry.current()
	first = core_.focused()
	core_.on_happened(first, to_hub.Limits(used={}, allowed=False, account="perso"))
	core_.on_happened(first, to_hub.Failed(text="rate_limit"))
	QApplication.processEvents()
	second = core_.sessions[conversation.id]
	assert fake(first).closed
	assert second is not first
	assert second.account.name == "pro"
	assert conversation.account == "pro"
	assert fake(second).sent == ["Continue."]
	assert to_face.AccountSwitched(account="pro") in peer.sent


class TerminalSession(FakeSession):
	terminal = True


def test_the_remote_control_mode_runs_a_session_per_conversation(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	core_.engine = TerminalSession  # type: ignore[assignment]
	first = core_.registry.current()
	core_.type("Range le projet.")
	assert spoken_conversations.answer(core_, "new", "la météo") == "New conversation: la météo."
	second = core_.registry.focused
	core_.type("Quel temps ?")
	assert list(core_.sessions) == [first.id, second]
	assert fake(core_.sessions[first.id]).sent == ["Range le projet."]
	assert fake(core_.sessions[second]).sent == ["Quel temps ?"]


def test_a_session_is_told_whether_the_hub_listens_as_it_starts(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	assert not core_.focused().hub_listens
	core_.sessions.clear()
	core_.hub = SimpleNamespace(link=SimpleNamespace(relay=SimpleNamespace(servers={})))  # type: ignore[assignment]
	assert core_.focused().hub_listens


def test_the_reasoning_read_in_the_transcript_of_a_remote_control_session_reaches_the_hub(core: tuple[app_module.Core, Peer]) -> None:
	core_, _peer = core
	told: list[tuple[str, to_hub.Events]] = []
	core_.focused()
	core_.hub = SimpleNamespace(link=SimpleNamespace(tell=lambda *event: told.append(event)))  # type: ignore[assignment]
	core_.hooks.thought.emit(core_.registry.focused, Thought("I should run the tests."))
	assert told == [(core_.registry.focused, to_hub.Thought(text="I should run the tests."))]


def test_her_face_is_told_the_hubs_tools_its_sister_sessions_take(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	servers = {"maps": {"type": "http", "url": "http://127.0.0.1:3/maps"}}
	link = SimpleNamespace(relay=SimpleNamespace(servers=servers))
	core_.hub = SimpleNamespace(link=link, tell_matrix=lambda: None)  # type: ignore[assignment]
	core_.face = SimpleNamespace(on_hello=lambda: None)  # type: ignore[assignment]
	core_.on_message(to_core.Hello(tools={}, phrases={}, matrix={}, groups=[]))
	assert [message.hub_servers for message in peer.sent if isinstance(message, to_face.Welcome)] == [servers]


def test_the_remote_control_mode_moves_to_another_claude_account_at_its_limits_never_to_codex(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, _peer = core
	core_.engine = TerminalSession  # type: ignore[assignment]
	core_.pool.accounts.append(Account("plus", engine="codex"))
	# The remote control mode learns of a limit from the turn it ends alone, its reset time with it
	for account in ("perso", "pro"):
		session = core_.focused()
		assert session.account.name == account
		core_.on_happened(session, to_hub.Failed(text="rate_limit", retry_at=2_000_000_000))
		QApplication.processEvents()
	assert core_.focused() is session


def offered(off: list[str]) -> to_core.Offer:
	""" What her face tells the core of the tools, with a matrix whose switches `off` are off. """
	groups = [
		to_core.OfferedGroup(
			id=group.id, title=group.title, theme=group.theme, servers=list(group.servers), vital=group.vital,
			tools=[action.name for action in held],
		) for group, held in actions.GROUPS
	]
	return to_core.Tools(tools={"main": [], "child": []}, phrases={}, matrix={"revision": 1, "off": off}, groups=groups)


def test_a_server_switched_off_is_denied_to_the_sessions_once_she_has_nothing_running(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	core_.switches.servers = {"blender": ["look", "generate_video"], "bot": ["send"]}
	core_.take_tools(offered([]), live=True)
	assert session.DENIED == []
	assert to_face.RestartWanted not in peer.kinds()

	core_.take_tools(offered(["other/blender/generate_video", "other/bot"]), live=True)
	assert session.DENIED == ["mcp__blender__generate_video", "mcp__bot"]
	assert peer.kinds()[-1] is to_face.RestartWanted
	assert to_face.Servers(servers=core_.switches.servers, denied=session.DENIED) in peer.sent

	core_.take_tools(offered(["other/blender/generate_video", "other/bot"]), live=True)
	assert peer.kinds()[-1] is to_face.Servers


def test_a_session_that_loads_a_new_server_makes_it_known_and_remembered(core: tuple[app_module.Core, Peer]) -> None:
	core_, peer = core
	core_.take_tools(offered(["other/blender"]), live=True)
	tools = ("Bash", "mcp__blender__look", "mcp__blender__generate_video")
	started = stream.Started("s1", "claude-opus-5-5", (("blender", "connected"),), tools)
	core_.on_happened(core_.focused(), started)  # type: ignore[arg-type]
	assert core_.switches.servers["blender"] == ["generate_video", "look"]
	assert mcp_servers.remembered() == core_.switches.servers
	assert session.DENIED == ["mcp__blender"]
	assert peer.kinds()[-2:] == [to_face.RestartWanted, to_face.Servers]

	denied = replace(started, tools=("Bash",))
	core_.on_happened(core_.focused(), denied)  # type: ignore[arg-type]
	assert core_.switches.servers["blender"] == ["generate_video", "look"]


def test_a_switch_set_from_the_hub_is_written_for_her_face_and_the_hub_gets_the_whole_matrix(
	core: tuple[app_module.Core, Peer],
) -> None:
	core_, _peer = core
	core_.switches.servers = {"bot": ["send"]}
	core_.take_tools(offered([]), live=True)
	core_.set_switch("other/bot/send", on=False)
	assert matrix.load().off == frozenset({"other/bot/send"})
	core_.take_tools(offered(["other/bot/send"]), live=True)
	tree = core_.matrix_tree()
	assert tree["off"] == ["other/bot/send"]
	assert {"id": "bot", "title": "bot", "tools": ["send"]} in tree["themes"][-1]["items"]
	minecraft = next(theme for theme in tree["themes"] if theme["id"] == "minecraft")
	assert "minecraft_quit" in minecraft["items"][0]["tools"]
	assert all(theme["id"] != "session" for theme in tree["themes"])


def test_a_codex_sister_reports_back_to_the_parent_in_the_same_folder(core: tuple[app_module.Core, Peer], tmp_path: Path) -> None:
	core_, _peer = core
	(tmp_path / "models_cache.json").write_text(
		'{"models":[{"visibility":"list","slug":"gpt-6.9-astra"},{"visibility":"list","slug":"gpt-6.10-astra"},'
		'{"visibility":"hide","slug":"gpt-7-astra"},{"visibility":"list","slug":"gpt-6-astra"}]}', encoding="utf-8",
	)
	core_.pool.accounts.append(Account("plus", tmp_path, engine="codex"))
	parent = core_.focused()
	core_.listener.config = replace(core_.listener.config, agent_model="astra")
	task = core_.sisters.resolve({
		"name": "Review", "brief": "Check the change", "folder": str(tmp_path), "effort": "high", "context": 120_000,
	})
	assert task["engine"] == "codex"
	core_.sisters.launch_sister(parent.conversation.id, task)
	child = next(entry for entry in core_.registry.conversations if entry.parent)
	assert child.cwd == str(tmp_path.resolve()) and child.model == "gpt-6.10-astra"
	assert child.reviewer == "auto_review" and child.account == "plus"
	assert child.autocompact == 120_000
	assert fake(core_.sessions[child.id]).sent == ["Check the change"]
	assert core_.registry.focused == parent.conversation.id
	core_.on_hook(child.id, event("Stop", last_assistant_message="Looks good"))
	assert fake(parent).sent[-1].endswith("Looks good")
	assert parent.account.engine == "claude"


@pytest.mark.parametrize("kind", ["sister", "ordinary"])
def test_a_claude_model_picked_on_the_hub_moves_a_chatgpt_conversation_to_claude_told_what_was_said(
	core: tuple[app_module.Core, Peer], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, kind: str,
) -> None:
	core_, _peer = core
	core_.pool.accounts.append(Account("plus", tmp_path, engine="codex"))

	def send(_message: to_hub.Frame) -> None:
		""" Stands in for the hub, which this test does not reach. """

	link = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path)
	monkeypatch.setattr(link, "send", send)
	core_.hub = HubBridge(link, core_)
	if kind == "sister":
		brief = {"name": "Quota", "brief": "Check the quota", "folder": str(tmp_path), "model": "gpt-6.3-astra"}
		core_.sisters.launch_sister(core_.focused().conversation.id, brief)
		conversation = next(entry for entry in core_.registry.conversations if entry.parent)
	else:
		conversation = core_.registry.adopt("phone-1", "Quota", "", str(tmp_path))
		conversation.account, conversation.model = "plus", "gpt-6.3-astra"
		core_.session_of(conversation).send("Check the quota")
	conversation.session = "th1"
	core_.on_hook(conversation.id, event("Stop", last_assistant_message="The ChatGPT usage limit is reached."))
	assert core_.sessions[conversation.id].account.name == "plus"

	history = "User: Check the quota\nClaire: The ChatGPT usage limit is reached.\n"
	core_.hub.on_message(decoded({"kind": "model", "conversation": conversation.id, "model": "sonnet"}))
	core_.hub.on_message(decoded({
		"kind": "prompt", "conversation": conversation.id, "session": "th1", "account": "plus",
		"model": "sonnet", "text": "continue", "history": history,
	}))
	moved = fake(core_.sessions[conversation.id])
	assert moved.account.engine == "claude" and moved.sent == [history + "continue"]
	assert conversation.account == moved.account.name and not conversation.session


@pytest.fixture
def paired(
	core: tuple[app_module.Core, Peer], tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> tuple[app_module.Core, list[to_hub.Frame]]:
	""" Her core on two Claude accounts and a ChatGPT one, and what it tells the hub. """
	core_, _peer = core
	core_.pool = Pool([Account("pro", tmp_path / "pro"), Account("max", tmp_path / "max"), Account("plus", tmp_path, engine="codex")])
	link, told = HubLink("token", "wss://hub.test/ws/runner", local=tmp_path), list[to_hub.Frame]()
	monkeypatch.setattr(link, "send", told.append)
	core_.hub = HubBridge(link, core_)
	return core_, told


def written(projects: Path, session_id: str, text: str) -> Path:
	transcript = projects / "D--site" / f"{session_id}.jsonl"
	transcript.parent.mkdir(parents=True, exist_ok=True)
	transcript.write_text(text, encoding="utf-8")
	return transcript


def test_an_account_picked_on_the_hub_during_a_turn_takes_the_next_one_with_the_transcript_even_after_it_hit_its_limits(
	paired: tuple[app_module.Core, list[to_hub.Frame]], tmp_path: Path,
) -> None:
	core_, told = paired
	assert core_.hub
	conversation = core_.registry.adopt("phone-1", "Site", "s1")
	conversation.account = "pro"
	core_.pool.update("max", {"five_hour": 1.0}, {}, allowed=False)
	first = fake(core_.session_of(conversation))
	first.busy = True

	core_.hub.on_message(decoded({"kind": "model", "conversation": "phone-1", "account": "max"}))
	assert core_.session_of(conversation) is first and not first.closed
	written(tmp_path / "pro" / "projects", "s1", "the whole turn")
	core_.on_hook("phone-1", event("Stop", last_assistant_message="Fait."))

	core_.hub.on_message(decoded({
		"kind": "prompt", "conversation": "phone-1", "session": "s1", "account": "max", "history": "User: Site\n",
		"text": "Et le pied ?",
	}))
	second = fake(core_.sessions["phone-1"])
	assert (first.closed, second.account.name, second.sent) == (True, "max", ["Et le pied ?"])
	assert (tmp_path / "max" / "projects" / "D--site" / "s1.jsonl").read_text(encoding="utf-8") == "the whole turn"
	session = to_hub.Event(conversation="phone-1", event=to_hub.Session(session="s1", account="max"))
	assert session in told

	# Refused by its plan, the turn goes on elsewhere as any other
	core_.on_happened(second, to_hub.Failed(text="rate_limit", retry_at=2_000_000_000))  # type: ignore[arg-type]
	QApplication.processEvents()
	assert (conversation.account, fake(core_.sessions["phone-1"]).sent) == ("pro", ["Continue."])


def test_a_prompt_naming_an_account_the_app_forgot_the_pick_of_still_resumes_the_transcript_another_wrote(
	paired: tuple[app_module.Core, list[to_hub.Frame]], tmp_path: Path,
) -> None:
	core_, _told = paired
	assert core_.hub
	conversation = core_.registry.adopt("phone-1", "Site", "s1")
	conversation.account = "pro"
	written(tmp_path / "pro" / "projects", "s1", "said on Pro")
	core_.hub.on_message(decoded({"kind": "prompt", "conversation": "phone-1", "session": "s1", "account": "max", "text": "Encore."}))
	assert core_.sessions["phone-1"].account.name == "max"
	assert (tmp_path / "max" / "projects" / "D--site" / "s1.jsonl").read_text(encoding="utf-8") == "said on Pro"


def test_an_account_picked_by_hand_is_kept_near_its_limits_across_restarts_until_it_refuses_a_turn(
	paired: tuple[app_module.Core, list[to_hub.Frame]], tmp_path: Path,
) -> None:
	core_, told = paired
	assert core_.hub
	conversation = core_.registry.adopt("phone-1", "Site", "s1", account="pro")
	core_.registry.focus(conversation)

	def restart() -> None:
		""" The app starts again, and reads that Max is full, which refuses no turn of the conversation yet. """
		core_.sessions.clear()
		core_.registry = Registry(tmp_path / "conversations.json", tmp_path / "session_id")
		core_.pool = Pool(core_.pool.accounts)
		core_.pool.update("max", {"five_hour": 1.0}, {}, allowed=False)

	core_.hub.on_message(decoded({"kind": "model", "conversation": "phone-1", "account": "max"}))
	# Neither the restart nor the hub coming back undoes a pick that no prompt followed yet
	restart()
	told.clear()
	core_.hub.on_focus()
	assert to_hub.Event(conversation="phone-1", event=to_hub.Session(session="s1", account="max")) in told
	core_.type("Encore.")
	assert core_.focused().account.name == "max"

	restart()
	core_.type("Et le pied ?")
	held = core_.focused()
	assert held.account.name == "max"

	told.clear()
	core_.on_happened(held, to_hub.Limits(used={}, allowed=False, account="max"))
	core_.on_happened(held, to_hub.Failed(text="rate_limit"))
	QApplication.processEvents()
	assert (core_.focused().account.name, fake(core_.focused()).sent) == ("pro", ["Continue."])
	assert to_hub.Event(conversation="phone-1", event=to_hub.Session(session="s1", account="pro")) in told

	# A prompt the hub sent before it heard of the refusal does not hold the account again
	core_.hub.on_message(decoded({
		"kind": "prompt", "conversation": "phone-1", "session": "s1", "account": "max", "account_picked": True,
		"text": "Et la tête ?",
	}))
	restart()
	assert core_.focused().account.name == "pro"


@pytest.mark.parametrize(("picked", "account"), [(True, "max"), (False, "pro")])
def test_a_conversation_the_hub_hands_over_keeps_an_account_near_its_limits_only_when_picked_by_hand(
	paired: tuple[app_module.Core, list[to_hub.Frame]], *, picked: bool, account: str,
) -> None:
	core_, _told = paired
	assert core_.hub
	core_.pool.update("max", {"five_hour": 1.0}, {}, allowed=False)
	known = {"session": "s1", "account": "max", "account_picked": picked}
	core_.hub.on_message(decoded({"kind": "conversations", "conversations": [{"id": "phone-1", "runner": "server"} | known]}))
	core_.hub.on_message(decoded({"kind": "focus", "conversation": "phone-1"}))
	assert core_.focused().account.name == account

	core_.hub.on_message(decoded({"kind": "prompt", "conversation": "phone-2", "text": "Encore."} | known))
	assert core_.sessions["phone-2"].account.name == account


@pytest.mark.parametrize(("clock", "account"), [(1_999, "pro"), (2_000, "max")])
@pytest.mark.parametrize(("used", "failed"), [
	({"five_hour": 0.95, "seven_day": 0.2}, None),
	({"five_hour": 1.0, "seven_day": 0.2}, to_hub.Failed(text="rate_limit")),
	({}, to_hub.Failed(text="rate_limit", retry_at=2_000)),
], ids=["near", "refused", "refused without figures"])
def test_a_closed_conversation_stays_on_its_account_once_the_limits_told_of_it_reset(
	paired: tuple[app_module.Core, list[to_hub.Frame]], monkeypatch: pytest.MonkeyPatch,
	used: dict[str, float], failed: to_hub.Failed | None, clock: int, account: str,
) -> None:
	core_, _told = paired
	now = SimpleNamespace(time=lambda: 1_000)
	monkeypatch.setattr("clairechan.conversations.accounts.time", now)
	other = core_.session_of(core_.registry.adopt("phone-1", "Site", "s1", account="max"))
	resets = {"five_hour": 2_000, "seven_day": 9_000}
	core_.on_happened(other, to_hub.Limits(used=used, allowed=not failed, account="max", resets=resets))
	if failed:
		core_.on_happened(other, failed)
		QApplication.processEvents()

	now.time = lambda: clock
	assert core_.session_of(core_.registry.adopt("phone-2", "Menu", "s2", account="max")).account.name == account


def test_a_conversation_put_on_chatgpt_then_back_on_claude_is_told_what_was_said_each_time(
	paired: tuple[app_module.Core, list[to_hub.Frame]], tmp_path: Path,
) -> None:
	core_, _told = paired
	assert core_.hub
	conversation = core_.registry.adopt("phone-1", "Site", "phone-1")
	conversation.account, conversation.model = "pro", "opus"
	written(tmp_path / "pro" / "projects", "phone-1", "what Claude knew")
	prompt = {"kind": "prompt", "conversation": "phone-1", "history": "User: Site\n", "text": "Encore."}

	core_.hub.on_message(decoded({"kind": "model", "conversation": "phone-1", "account": "plus"}))
	core_.hub.on_message(decoded(prompt | {"session": "phone-1", "account": "plus"}))
	codex = fake(core_.sessions["phone-1"])
	assert (codex.account.name, codex.sent, conversation.session) == ("plus", ["User: Site\nEncore."], "")

	conversation.session = "th1"
	core_.on_hook("phone-1", event("Stop", session_id="th1", last_assistant_message="Fait."))
	core_.hub.on_message(decoded({"kind": "model", "conversation": "phone-1", "account": "max"}))
	core_.hub.on_message(decoded(prompt | {"session": "th1", "account": "max"}))
	claude = fake(core_.sessions["phone-1"])
	assert (claude.account.name, claude.sent) == ("max", ["User: Site\nEncore."])


def test_a_chatgpt_turn_drives_the_pc_hooks_and_permissions(
	core: tuple[app_module.Core, Peer], tmp_path: Path, monkeypatch: pytest.MonkeyPatch, session_files: None,
) -> None:
	core_, peer = core
	core_.engine = app_module.StreamSession
	core_.pool.accounts.append(Account("plus", tmp_path, engine="codex"))
	core_.listener.corrector = SimpleNamespace(remember=lambda *_args: None)  # type: ignore[attr-defined]
	fake_codex = Path(__file__).with_name("fake_codex.py")
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, str(fake_codex), str(tmp_path / "log")))
	conversation = core_.registry.current()
	conversation.cwd, conversation.session = str(tmp_path), "claude-thread"
	core_.type("/model gpt-6.3-astra")
	assert not conversation.model and to_face.ConfirmModel in peer.kinds()
	core_.on_message(to_core.ConfirmModel(conversation=conversation.id, model="gpt-6.3-astra"))
	agent = core_.focused()
	try:
		eventually(agent.started.is_set, "Codex to open its thread before the first prompt")
		assert conversation.session == "th1" and conversation.account == "plus"
		agent.send("push")
		eventually(lambda: core_.permissions.open, "the permission request to reach the PC")
		assert agent.busy
		core_.permissions.answer(next(iter(core_.permissions.open)), allowed=False)
		eventually(lambda: not agent.occupied, "Codex's turn to end")
		assert to_face.Permission in peer.kinds()
		assert any(isinstance(frame, to_face.Hook) and isinstance(frame.event, hooks.Stop) for frame in peer.sent)
	finally:
		core_.drop(agent)

