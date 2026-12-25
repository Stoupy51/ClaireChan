""" A runner: its conversations on a Claude Code played by `fake_claude.py`, and what it tells the hub of them. """
# Imports
import asyncio
import contextlib
import json
import os
import sys
from pathlib import Path

import pytest
import recording
from hub_clients import decoded
from stouputils.typing import JsonDict
from waiting import eventually_async
from websockets.asyncio import server as websocket_server
from websockets.exceptions import ConnectionClosedError

import clairechan.engines.codex_process as codex_module
import clairechan.engines.engine as engine_module
import clairechan.engines.process as process_module
import clairechan.hub_protocol.connection as connection_module
from clairechan.claude_code import Choice
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.permission import CHAT_ABOUT_IT
from clairechan.hub_protocol import to_hub, to_runner
from clairechan.hub_protocol.connection import Socket, carry_out
from clairechan.runner.client import Runner

# Constants
FAKE_CLAUDE: Path = Path(__file__).with_name("fake_claude.py")
FAKE_CODEX: Path = Path(__file__).with_name("fake_codex.py")
WAIT_S: float = 20.0


# Classes
class Hub:
	""" Stands in for the hub's WebSocket, keeping what the runner sends. """

	def __init__(self) -> None:
		self.sent: list[JsonDict] = []

	async def send(self, message: str) -> None:
		recording.RECORDER.wire(recording.RUNNER_TO_HUB, message)
		self.sent.append(json.loads(message))

	def events(self) -> list[JsonDict]:
		""" What the runner told of its conversations, each event with the conversation it is about. """
		return [{"conversation": message["conversation"], **message["event"]} for message in self.sent if message["kind"] == "event"]

	def types(self) -> list[object]:
		return [event["kind"] for event in self.events()]


class Waiting:
	""" A runner that counts the times the hub opened a connection to it. """
	machine = "pc"

	def __init__(self) -> None:
		self.socket: Socket | None = None
		self.loop = None
		self.opened = 0

	async def handle(self, message: to_runner.Message) -> None:
		return None

	async def connected(self) -> None:
		self.opened += 1


class Stubborn(engine_module.Engine[str]):
	""" An agent that ignores SIGTERM, telling that it does so on its first line. """
	name = "stubborn"
	ready: asyncio.Event

	def parse(self, line: str) -> list[str]:
		return [line]

	async def on_message(self, message: str) -> None:
		self.ready.set()


# Functions
async def wait_for(hub: Hub, kind: str) -> dict[str, object]:
	found = await eventually_async(lambda: [message for message in hub.events() if message["kind"] == kind], f"a {kind} told", WAIT_S)
	return found[-1]


def test_a_conversation_whose_agent_died_and_was_prompted_while_the_hub_was_told_keeps_the_new_one(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	class SlowHub(Hub):
		""" Tells it is sending the death of the agent, and sends it only once the test lets it. """

		def __init__(self) -> None:
			super().__init__()
			self.sending, self.release = asyncio.Event(), asyncio.Event()

		async def send(self, message: str) -> None:
			if json.loads(message)["event"]["kind"] == "died":
				self.sending.set()
				await self.release.wait()
			await super().send(message)

	async def scenario() -> None:
		hub = SlowHub()
		runner = Runner("pc", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		prompt: dict[str, object] = {"kind": "prompt", "conversation": "c1", "text": "bonjour"}
		await runner.handle(decoded(prompt))
		await wait_for(hub, "reply")
		old = runner.processes["c1"].process
		assert old
		old.kill()
		async with asyncio.timeout(WAIT_S):
			await hub.sending.wait()
		await runner.handle(decoded(prompt))
		hub.release.set()
		await wait_for(hub, "died")
		new = runner.processes["c1"].process
		assert new and new is not old and new.returncode is None
		await runner.close()

	asyncio.run(scenario())


def test_a_runner_tells_the_hub_what_its_conversation_does_and_relays_the_users_answer(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	seen = tmp_path / "seen.jsonl"
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(seen)))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("pc", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "session": "", "account": "", "text": "bonjour"}))
		assert (await wait_for(hub, "reply"))["text"] == "Done: bonjour"
		assert hub.types()[:5] == ["session", "limits", "said", "place", "reply"]
		session = {"kind": "session", "session": "fake", "account": "perso"}
		assert hub.sent[0] == {"kind": "event", "conversation": "c1", "event": session}
		assert runner.pool.room("perso") == 0.75

		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "write notes.txt"}))
		assert (await wait_for(hub, "asked"))["input"] == {"file_path": "notes.txt"}
		await runner.handle(decoded({"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": True}))
		assert (await wait_for(hub, "answered"))["request"] == "r1"
		await eventually_async(lambda: "control_response" in seen.read_text(encoding="utf-8"), "the answer to reach the agent", WAIT_S)
		rows = map(json.loads, seen.read_text(encoding="utf-8").splitlines())
		answer = next(row for row in rows if row["type"] == "control_response")
		assert answer["response"]["response"] == {"behavior": "allow", "updatedInput": {"file_path": "notes.txt"}}
		await runner.close()

	asyncio.run(scenario())


def test_lines_that_are_not_events_are_skipped_and_the_conversation_goes_on(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("pc", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "junk"}))
		assert (await wait_for(hub, "reply"))["text"] == "Done: junk"
		await wait_for(hub, "context")
		await runner.close()

	asyncio.run(scenario())


def test_a_conversation_runs_with_the_model_and_effort_picked_on_the_hub_and_starts_again_once_they_change(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		for model, effort in (("", ""), ("haiku", "high"), ("haiku", "high")):
			hub.sent.clear()
			prompt: dict[str, object] = {"kind": "prompt", "conversation": "c1", "text": "bonjour"}
			await runner.handle(decoded(prompt | {"model": model, "effort": effort}))
			await wait_for(hub, "reply")
		assert (await wait_for(hub, "place"))["effort"] == "high"
		await runner.close()

	asyncio.run(scenario())
	starts = [json.loads(line) for line in (tmp_path / "seen.argv").read_text(encoding="utf-8").splitlines()]
	picked = [{name: argv[argv.index(name) + 1] for name in ("--model", "--effort") if name in argv} for argv in starts]
	assert picked == [{"--model": "sonnet"}, {"--model": "haiku", "--effort": "high"}]


@pytest.mark.parametrize(("verdict", "sent"), [
	pytest.param({"allowed": True, "answers": {"Which color?": "Red"}}, {"behavior": "allow"}, id="the option picked"),
	pytest.param({"allowed": False}, {"behavior": "deny", "message": CHAT_ABOUT_IT}, id="chat about it"),
])
def test_the_phone_answers_claudes_question_with_an_option_or_refuses_it_to_talk_it_over(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, verdict: dict[str, object], sent: dict[str, object],
) -> None:
	seen = tmp_path / "seen.jsonl"
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(seen)))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "session": "", "account": "", "text": "ask"}))
		detail = (await wait_for(hub, "asked"))["detail"]
		assert detail["questions"][0]["options"] == [{"label": "Red", "description": "Warm"}]  # type: ignore[index]
		await runner.handle(decoded({"kind": "verdict", "conversation": "c1", "request": "r1", **verdict}))
		await wait_for(hub, "reply")
		answer = sent_answers(seen)[0]
		assert sent.items() <= answer.items()
		assert answer.get("updatedInput", {}).get("answers") == verdict.get("answers")
		await runner.close()

	asyncio.run(scenario())


def test_after_each_reply_and_when_the_hub_asks_a_runner_tells_what_fills_the_context(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "context", "conversation": "c1"}))
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "session": "", "account": "", "text": "bonjour"}))
		context = await wait_for(hub, "context")
		assert hub.types().index("reply") < hub.types().index("context")
		assert (context["used"], context["window"], context["model"]) == (1200, 200_000, "claude-sonnet-5-5")
		assert context["categories"] == [
			{"id": "messages", "name": "Messages", "tokens": 1200, "kind": "used"},
			{"id": "free_space", "name": "Free space", "tokens": 198_800, "kind": "free"},
		]
		assert (context["mcp_tools"], context["mcp_deferred"], context["agents"]) == ([], ["mcp__a__b"], [])

		hub.sent.clear()
		await runner.handle(decoded({"kind": "context", "conversation": "c1"}))
		await wait_for(hub, "context")
		await runner.close()

	asyncio.run(scenario())


def test_a_runner_tells_the_hub_which_tool_call_failed_and_the_pictures_one_returned(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("pc", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "session": "", "account": "", "text": "screenshot"}))
		await wait_for(hub, "reply")
		tools = [(message["tool"], message["use"]) for message in hub.events() if message["kind"] == "tool"]
		assert tools == [("mcp__clairechan__screenshot", "t1"), ("Bash", "t2")]
		results = [message for message in hub.events() if message["kind"] == "result"]
		assert [{key: message[key] for key in ("use", "failed", "text", "images")} for message in results] == [
			{"use": "t1", "failed": False, "text": "", "images": [{"type": "image/png", "data": "iVBO"}]},
			{"use": "t2", "failed": True, "text": "Exit code 1", "images": []},
		]
		await runner.close()

	asyncio.run(scenario())


def test_a_turn_stopped_from_the_hub_ends_as_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "session": "", "account": "", "text": "work"}))
		await wait_for(hub, "session")
		await runner.handle(decoded({"kind": "stop", "conversation": "c1"}))
		assert (await wait_for(hub, "failed"))["text"] == "Stopped."
		await runner.close()

	asyncio.run(scenario())


def test_a_conversation_whose_claude_account_hits_its_limits_waits_for_an_explicit_codex_choice(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	seen_claude, seen_codex = tmp_path / "claude.jsonl", tmp_path / "codex.jsonl"
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(seen_claude)))
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, str(FAKE_CODEX), str(seen_codex)))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		pool = Pool([Account("claude", tmp_path / "claude"), Account("codex", tmp_path / "codex", engine="codex")])
		runner = Runner("server", "", pool)
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "bonjour"}))
		await wait_for(hub, "reply")
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "limit"}))
		await wait_for(hub, "failed")
		assert runner.processes["c1"].account.name == "claude"
		assert not seen_codex.exists()
		await runner.handle(decoded({
			"kind": "prompt", "conversation": "c1", "account": "claude", "model": "gpt-6.3-astra",
			"history": "User: bonjour\nClaire: Done: bonjour\nUser: limit\n", "text": "Continue.",
		}))
		reply = await wait_for_text(hub, "Codex:")
		assert "User: bonjour\nClaire: Done: bonjour\nUser: limit" in reply
		assert runner.processes["c1"].account.name == "codex"

		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "push", "model": "gpt-6.3-astra"}))
		asked = await wait_for(hub, "asked")
		assert asked["input"] == {"command": "git push"}
		await runner.handle(decoded({"kind": "verdict", "conversation": "c1", "request": asked["request"], "allowed": False}))
		assert await wait_for_text(hub, "Codex: push") == "Codex: push (decline)"
		assert any(event.get("account") == "codex" and event["kind"] == "limits" for event in hub.events())
		context = await wait_for(hub, "context")
		assert (context["used"], context["window"]) == (15985, 258400)
		await runner.close()

	asyncio.run(scenario())


async def wait_for_text(hub: Hub, start: str) -> str:
	""" The text of the last reply that starts with `start`. """
	found = await eventually_async(lambda: [text for text in replies(hub) if text.startswith(start)], f"a reply to {start}", WAIT_S)
	return found[-1]


def replies(hub: Hub) -> list[str]:
	return [str(message["text"]) for message in hub.events() if message["kind"] == "reply"]



def test_a_runner_refused_for_its_version_says_so_once_and_tries_again_at_its_slowest_pace(
	monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
) -> None:
	monkeypatch.setattr(connection_module, "RETRY_S", (0.01, 0.3))
	reason = "The hub speaks clairechan.2, not clairechan.1"
	attempts: list[int] = []
	told: list[str] = []

	async def refuse(socket: websocket_server.ServerConnection) -> None:
		attempts.append(1)
		await socket.close(4426, reason)

	async def scenario() -> Waiting:
		runner = Waiting()
		async with websocket_server.serve(refuse, "127.0.0.1", 0) as hub:
			url = f"ws://127.0.0.1:{hub.sockets[0].getsockname()[1]}"
			with contextlib.suppress(TimeoutError):
				async with asyncio.timeout(1.5):
					await connection_module.serve(runner, url, "token", lambda: told.append("outdated"))
		return runner

	runner = asyncio.run(scenario())
	assert (told, runner.opened) == (["outdated"], 0)
	assert 2 <= len(attempts) <= 8
	assert (caplog.text.count("speak other protocols"), caplog.text.count(reason)) == (1, 1)


class ClosedHub:
	""" Stands in for a socket whose hub went away. """

	async def send(self, message: str) -> None:
		raise ConnectionClosedError(None, None)


def test_events_told_while_the_hub_is_away_are_kept_and_sent_once_it_is_back(tmp_path: Path) -> None:
	async def scenario() -> None:
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = ClosedHub()
		agent = runner.process_of("c1", "", "perso", Choice())
		await runner.tell(agent, to_hub.Said(text="Je regarde."))
		await runner.tell(agent, to_hub.Reply(text="C'est fait."))
		hub = Hub()
		runner.socket = hub
		await runner.connected()
		assert [message["text"] for message in hub.events()] == ["Je regarde.", "C'est fait."]

	asyncio.run(scenario())


def test_a_message_of_the_hub_that_cannot_be_carried_out_fails_its_turn_and_leaves_the_runner_up(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", ("no-such-claude",))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		await carry_out(runner, hub, json.dumps({"kind": "prompt", "conversation": "c1", "text": "bonjour"}))
		assert hub.events()[0]["kind"] == "failed"
		assert hub.sent[0]["conversation"] == "c1"

	asyncio.run(scenario())


def test_a_frame_of_the_hub_of_an_unknown_kind_or_missing_a_field_is_logged_and_dropped_and_the_next_message_is_still_carried_out(
	caplog: pytest.LogCaptureFixture,
) -> None:
	class Recorder:
		""" Stands in for a runner, or for the PC app's core, which `carry_out` serves the same. """

		def __init__(self) -> None:
			self.machine = "pc"
			self.socket: Socket | None = None
			self.loop = None
			self.handled: list[to_runner.Message] = []

		async def handle(self, message: to_runner.Message) -> None:
			self.handled.append(message)

		async def connected(self) -> None:
			pass

	async def scenario() -> Recorder:
		hub, handler = Hub(), Recorder()
		unknown = json.dumps({"kind": "teleport", "conversation": "c1"})
		incomplete = json.dumps({"kind": "prompt", "conversation": "c1"})
		for frame in ("not json", "[1, 2]", unknown, incomplete):
			await carry_out(handler, hub, frame)
		await carry_out(handler, hub, json.dumps({"kind": "stop", "conversation": "c1"}))
		assert hub.sent == []
		return handler

	handler = asyncio.run(scenario())
	assert handler.handled == [to_runner.Stop(conversation="c1")]
	dropped = [record.getMessage() for record in caplog.records if record.getMessage().startswith("Dropped")]
	assert len(dropped) == 4
	assert ("'teleport'" in dropped[2], "`text`" in dropped[3]) == (True, True)


def test_a_permission_request_left_unanswered_stays_open_until_a_stop_refuses_it(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	seen = tmp_path / "seen.jsonl"
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(seen)))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "write notes.txt"}))
		await wait_for(hub, "asked")
		await asyncio.sleep(0.5)
		assert "expired" not in [message["kind"] for message in hub.events()]
		assert not seen.read_text(encoding="utf-8").count("control_response")
		assert not runner.processes["c1"].expiries

		await runner.handle(decoded({"kind": "stop", "conversation": "c1"}))
		await wait_for(hub, "failed")
		assert sent_answers(seen)[-1] == {"behavior": "deny", "message": "The user stopped the turn."}
		await runner.close()

	asyncio.run(scenario())


def test_a_permission_request_that_waited_as_long_as_the_hub_settings_permit_is_refused_and_told_to_the_hub(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	seen = tmp_path / "seen.jsonl"
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(seen)))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]), permission_wait_s=0.1)
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "write notes.txt"}))
		expired = await wait_for(hub, "expired")
		assert (expired["conversation"], expired["request"]) == ("c1", "r1")
		await wait_for(hub, "reply")
		assert sent_answers(seen) == [{"behavior": "deny", "message": "The user gave no answer in time."}]
		assert not runner.processes["c1"].expiries
		await runner.handle(decoded({"kind": "verdict", "conversation": "c1", "request": "r1", "allowed": True}))
		await asyncio.sleep(0.3)
		assert len(sent_answers(seen)) == 1
		await runner.close()

	asyncio.run(scenario())


def sent_answers(seen: Path) -> list[JsonDict]:
	""" The verdicts the runner sent Claude Code. """
	rows = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
	return [row["response"]["response"] for row in rows if row["type"] == "control_response"]


def test_a_codex_turn_stopped_from_the_hub_is_interrupted_and_ends_as_stopped(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	seen = tmp_path / "codex.jsonl"
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, str(FAKE_CODEX), str(seen)))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "", Pool([Account("codex", tmp_path / "codex", engine="codex")]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "work"}))
		await eventually_async(lambda: runner.processes["c1"].turn, "the turn to start", WAIT_S)  # type: ignore[attr-defined]
		await runner.handle(decoded({"kind": "stop", "conversation": "c1"}))
		assert (await wait_for(hub, "failed"))["text"] == "Stopped."
		assert '"method": "turn/interrupt", "params": {"threadId": "th1", "turnId": "tu1"}' in seen.read_text(encoding="utf-8")
		await runner.close()

	asyncio.run(scenario())


def test_a_forgotten_conversation_is_told_its_history_again_when_it_is_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		prompt: dict[str, object] = {"kind": "prompt", "conversation": "c1", "text": "bonjour", "history": "User: salut\n"}

		async def answer() -> object:
			hub.sent.clear()
			await runner.handle(decoded(prompt))
			return (await wait_for(hub, "reply"))["text"]

		assert await answer() == "Done: User: salut\nbonjour"
		assert await answer() == "Done: bonjour"
		await runner.handle(decoded({"kind": "forget", "conversation": "c1"}))
		assert await answer() == "Done: User: salut\nbonjour"
		await runner.close()

	asyncio.run(scenario())


@pytest.mark.skipif(sys.platform == "win32", reason="SIGTERM and process groups are POSIX ones")
def test_an_agent_that_ignores_sigterm_is_killed_after_the_time_given_instead_of_freezing_the_runner(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	monkeypatch.setattr(engine_module, "STOP_WAIT_S", 0.2)
	program = "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('ready', flush=True); time.sleep(600)"

	async def told(agent: engine_module.Engine[str], event: engine_module.Told) -> None:
		return None

	async def scenario() -> None:
		agent = Stubborn("c1", "", Account("perso"), told)
		agent.ready = asyncio.Event()
		await agent.launch((sys.executable, "-c", program), dict(os.environ), errors=False)
		process = agent.process
		assert process
		async with asyncio.timeout(WAIT_S):
			await agent.ready.wait()
			await agent.close()
		assert process.returncode and process.returncode < 0

	asyncio.run(scenario())



def test_codex_resumes_with_the_picked_model_effort_and_approvals(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	seen = tmp_path / "codex.jsonl"
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, str(FAKE_CODEX), str(seen)))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("pc", "opus", Pool([Account("claude", tmp_path / "claude"), Account("plus", tmp_path, engine="codex")]))
		runner.socket = hub
		for reviewer, limit in (("auto_review", 150_000), ("user", 0)):
			await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "hello", "account": "plus",
				"session": "old", "model": "gpt-6.3-astra", "effort": "high", "reviewer": reviewer, "autocompact": limit}))
			await wait_for(hub, "reply")
			hub.sent.clear()
		await runner.close()

	asyncio.run(scenario())
	rows = [json.loads(line) for line in seen.read_text(encoding="utf-8").splitlines()]
	for method in ("thread/start", "thread/resume"):
		params = [row["params"] for row in rows if row.get("method") == method]
		assert [row["approvalsReviewer"] for row in params] == ["auto_review", "user"]
		assert [row["config"]["model_auto_compact_token_limit"] for row in params] == [150_000, 120_000]
		assert all(row["model"] == "gpt-6.3-astra" and row["config"]["model_reasoning_effort"] == "high" for row in params)
		assert all(row["sandbox"] == "workspace-write" and row["approvalPolicy"] == "on-request" for row in params)
	assert any(row.get("method") == "thread/inject_items" for row in rows)

