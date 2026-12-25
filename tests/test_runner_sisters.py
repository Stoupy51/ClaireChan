""" The sister sessions of a runner's machine: what the folder of a Claude account keeps of them, told to the hub and shown there. """
# Imports
import asyncio
import json
import os
import shutil
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner, send
from stouputils.typing import JsonDict
from test_runner import Hub
from waiting import eventually_async

from clairechan.claude_code import attached, background, terminal, transcripts
from clairechan.conversations.accounts import Account, Pool
from clairechan.hub.store import Store
from clairechan.hub_protocol import sister_asks, sister_jobs, to_hub, to_runner
from clairechan.hub_protocol.sisters import Made, made
from clairechan.runner import sisters
from clairechan.runner.client import Runner
from clairechan.runner.sisters import Sisters

# Constants
STARTED: float = time.time() - 3600
""" When the sessions of the tests got their prompt: before the runner first reads them. """
PROMPT: JsonDict = {"type": "user", "message": {"content": "Range le serveur."}, "cwd": "/srv/site"}
CALL: JsonDict = {"type": "tool_use", "id": "t1", "name": "Bash", "input": {"command": "sleep 60", "run_in_background": True}}
TOOL: JsonDict = {"type": "assistant", "message": {"id": "m1", "usage": {"output_tokens": 7}, "content": [CALL]}}
TEXT: JsonDict = {"type": "text", "text": "Rangé."}
SAID: JsonDict = {"type": "assistant", "message": {"id": "m2", "usage": {"output_tokens": 5}, "content": [TEXT]}}


# Classes
@dataclass(frozen=True)
class Machine:
	""" The folder of the Claude account the sister sessions run on, as Claude Code writes it. """
	folder: Path

	def write(self, child_id: str, *entries: JsonDict) -> None:
		""" Adds entries to a session's transcript, each written a minute after the one before. """
		transcript = self.folder / "projects" / "-srv-site" / f"session-{child_id}.jsonl"
		transcript.parent.mkdir(parents=True, exist_ok=True)
		with transcript.open("a+", encoding="utf-8") as file:
			file.seek(0)
			for number, entry in enumerate(entries, start=len(file.readlines())):
				file.write(json.dumps(entry | {"timestamp": moment(STARTED + 60 * number)}) + "\n")

	def job(self, child_id: str, state: str, updated: float) -> None:
		""" Keeps a session whose process runs while its state is "working". """
		job = self.folder / "jobs" / child_id / "state.json"
		job.parent.mkdir(parents=True, exist_ok=True)
		job.write_text(json.dumps({
			"state": state, "sessionId": f"session-{child_id}", "name": "Inventaire", "updatedAt": moment(updated),
			"respawnFlags": ["--effort", "max", "--model", "claude-opus-5-6"],
		}), encoding="utf-8")
		process = self.folder / "sessions" / f"{child_id}.json"
		process.parent.mkdir(exist_ok=True)
		process.unlink(missing_ok=True)
		if state == "working":
			row = {"pid": os.getpid(), "sessionId": f"session-{child_id}", "status": "busy", "jobId": child_id}
			process.write_text(json.dumps(row), encoding="utf-8")

	def pool(self) -> Pool:
		return Pool([Account("max", self.folder)])


# Functions
def moment(at: float) -> str:
	return datetime.fromtimestamp(at, UTC).isoformat()


@pytest.fixture
def machine(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Machine:
	monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "default"))
	monkeypatch.setattr(sisters, "AT_REST", tmp_path / "sisters.json")
	monkeypatch.setattr(sisters, "POLL_S", 0.01)
	return Machine(tmp_path / "account")


def kept_in(told: list[to_hub.Child]) -> Callable[[to_hub.Child | to_hub.Event], bool]:
	""" Keeps what a machine tells of its sister sessions, leaving out the account each runs on. """
	def keep(message: to_hub.Child | to_hub.Event) -> bool:
		if isinstance(message, to_hub.Child):
			told.append(message)
		return True
	return keep


def listed(child: str, runner: str = "server") -> dict[str, to_runner.Listed]:
	return {"child-ab12": to_runner.Listed("child-ab12", title="Inventaire", runner=runner, child=child)}


def test_a_sister_session_of_the_server_shows_on_the_hub_with_its_state_its_thread_and_in_the_live_view(
	store: Store, client: TestClient, machine: Machine,
) -> None:
	phone, server = store.pair("phone", "client"), store.pair("server", "runner")
	headers = {"Authorization": f"Bearer {phone}"}
	machine.job("ab12", "working", time.time())
	machine.write("ab12", PROMPT, TOOL)
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, server) as on_server:
		def tell(child: to_hub.Child | to_hub.Event) -> bool:
			send(on_server, child)
			return True

		here = Sisters("server", machine.pool(), tell, {})
		assert here.scan({}) == ["child-ab12"]
		shown = receive_until(user, "conversation")
		assert [shown[key] for key in ("title", "runner", "child", "model", "effort", "cwd", "session")] == [
			"Inventaire", "server", "running", "opus", "max", "/srv/site", "session-ab12",
		]
		# The account whose folder keeps its job, as a conversation's session tells its own
		assert receive_until(user, "conversation")["account"] == "max"
		# The steps written before the runner read them have the time they were written at
		events = client.get("/api/conversations/child-ab12/events", headers=headers).json()
		assert [(event["kind"], round(event["at"] - STARTED)) for event in events] == [("prompt", 0), ("tool", 60)]
		[session] = client.get("/api/live", headers=headers).json()["sessions"]
		assert (session["conversation"], session["tools"], round(session["since"] - STARTED)) == ("child-ab12", 1, 0)

		machine.write("ab12", SAID)
		machine.job("ab12", "done", time.time())
		assert here.scan(listed("running")) == []
		while (shown := receive_until(user, "conversation"))["child"] != "done":
			pass
		assert round(shown["updated"] - STARTED) == 120
		[session] = client.get("/api/live", headers=headers).json()["sessions"]
		assert session["ended"]["text"] == "Rangé."
	assert [event["kind"] for event in store.events("child-ab12")] == ["prompt", "tool", "said", "reply"]


def test_a_sister_session_at_rest_is_told_once_and_stays_deleted_until_it_works_again(machine: Machine) -> None:
	told: list[to_hub.Child] = []
	machine.job("ab12", "failed", STARTED)
	machine.write("ab12", PROMPT, SAID)
	here = Sisters("server", machine.pool(), kept_in(told), {})
	here.scan({})
	assert [(child.state, [event["kind"] for event in child.events]) for child in told] == [("failed", ["prompt", "said", "reply"])]

	here.scan(listed("failed"))
	here.scan({})
	again = Sisters("server", machine.pool(), kept_in(told), {})
	again.scan(listed("failed"))
	again.scan({})
	assert len(told) == 1

	machine.job("ab12", "working", time.time())
	machine.write("ab12", PROMPT)
	here.scan({})
	assert (told[-1].state, told[-1].start, len(told[-1].events)) == ("running", 0, 4)


def test_a_session_ended_long_ago_is_told_only_to_a_hub_that_believes_it_at_work(machine: Machine) -> None:
	told: list[to_hub.Child] = []
	machine.job("ab12", "done", time.time() - 30 * 86400)
	machine.write("ab12", PROMPT, SAID)
	here = Sisters("server", machine.pool(), kept_in(told), {})
	here.scan({})
	assert told == []
	here.scan(listed("running"))
	assert [child.state for child in told] == ["done"]


def test_a_sister_session_removed_from_the_machine_is_told_ended_and_one_of_another_machine_left_alone(machine: Machine) -> None:
	told: list[to_hub.Child] = []
	here = Sisters("server", machine.pool(), kept_in(told), {})
	here.scan(listed("running", runner="pc"))
	here.scan(listed("done"))
	assert told == []
	here.scan(listed("running"))
	assert [(child.conversation, child.state, child.title) for child in told] == [("child-ab12", "done", "Inventaire")]


def test_a_sister_session_is_told_from_its_start_after_a_message_the_hub_may_not_have_had(machine: Machine) -> None:
	told: list[to_hub.Child] = []
	answers = iter([True, False, True])

	def tell(child: to_hub.Child | to_hub.Event) -> bool:
		if isinstance(child, to_hub.Event):
			return True
		told.append(child)
		return next(answers)

	machine.job("ab12", "working", time.time())
	machine.write("ab12", PROMPT)
	here = Sisters("server", machine.pool(), tell, {})
	here.scan({})
	machine.write("ab12", TOOL)
	with pytest.raises(ConnectionError):
		here.scan(listed("running"))
	here.scan(listed("running"))
	assert [(child.start, len(child.events)) for child in told] == [(0, 1), (1, 1), (0, 2)]


def test_a_sister_session_that_cannot_be_read_leaves_the_others_told(machine: Machine, monkeypatch: pytest.MonkeyPatch) -> None:
	told: list[to_hub.Child] = []

	def lost(_child_id: str, _config: Path | None) -> background.Row:
		raise ValueError("claude agents answered nothing")

	monkeypatch.setattr(background, "row_of", lost)
	# One cut in the middle of its turn, of which only Claude Code knows what it became
	machine.job("ab12", "blocked", time.time())
	machine.job("cd34", "working", time.time())
	machine.write("cd34", PROMPT)
	assert Sisters("server", machine.pool(), kept_in(told), {}).scan({}) == ["child-cd34"]
	assert [child.conversation for child in told] == ["child-cd34"]


def test_a_long_transcript_is_told_in_parts_that_follow_one_another_and_only_what_the_hub_lacks(
	machine: Machine, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(transcripts, "READ_BYTES", 1)
	first: list[to_hub.Child] = []
	machine.job("ab12", "working", time.time())
	machine.write("ab12", PROMPT, TOOL, SAID)
	here = Sisters("server", machine.pool(), kept_in(first), {})
	here.scan({})
	parts = [(child.start, [event["kind"] for event in child.events]) for child in first]
	assert parts == [(0, ["prompt"]), (1, ["tool"]), (2, ["said"])]

	again: list[to_hub.Child] = []
	machine.write("ab12", PROMPT)
	Sisters("server", machine.pool(), kept_in(again), here.teller.kept).scan(listed("running"))
	fresh = [(child.start, [event["kind"] for event in child.events]) for child in again if child.events]
	assert fresh == [(3, ["reply", "prompt"])]


def test_a_sister_session_whose_turn_was_stopped_is_at_rest_though_its_job_still_says_it_works(machine: Machine) -> None:
	machine.job("ab12", "working", time.time())
	machine.write("ab12", PROMPT)
	process = machine.folder / "sessions" / "ab12.json"
	process.write_text(process.read_text(encoding="utf-8").replace("busy", "idle"), encoding="utf-8")
	told: list[to_hub.Child] = []
	Sisters("server", machine.pool(), kept_in(told), {}).scan({})
	assert [child.state for child in told] == ["done"]


def test_a_runner_does_what_the_hub_asks_of_a_sister_session_and_makes_one_of_its_conversations(
	machine: Machine, monkeypatch: pytest.MonkeyPatch,
) -> None:
	typed: list[str] = []
	commands: list[tuple[str, ...]] = []

	class Terminal:
		""" Stands in for the pseudo-terminal of `claude attach`: draws the prompt box, then keeps what is typed until it closes. """
		def __init__(self) -> None:
			self.closed, self.written = threading.Event(), len(typed)

		def read(self, _size: int) -> str:
			if len(typed) > self.written or self.closed.wait(0.05):
				raise EOFError
			return f"\x1b[H{terminal.RULE * 3}\r\n{terminal.PROMPT} "

		def write(self, text: str) -> None:
			typed.append(text)

		def close(self, *, force: bool) -> None:
			self.closed.set()

	def spawn(*_: object, **__: object) -> Terminal:
		return Terminal()

	def run(*arguments: str, **_: object) -> subprocess.CompletedProcess[str]:
		commands.append(arguments)
		started = arguments[2].removeprefix("session-") if arguments[0] == "--bg" else ""
		return subprocess.CompletedProcess(arguments, 0, f"backgrounded - {started} - Tests", "")

	def agents(*_: str, **__: object) -> subprocess.CompletedProcess[str]:
		row = {"id": "ef56", "kind": "background", "state": "blocked", "status": "idle", "name": "Vieille"}
		return subprocess.CompletedProcess((), 0, json.dumps([row]), "")

	monkeypatch.setattr(attached, "spawn", spawn)
	monkeypatch.setattr(attached, "SUBMIT_S", 0)
	monkeypatch.setattr(sister_jobs, "run", run)
	monkeypatch.setattr(background, "run", agents)

	async def scenario() -> None:
		hub = Hub()
		here = Runner("server", "sonnet", machine.pool())
		here.socket = hub
		await here.connected()
		machine.job("ab12", "working", time.time())
		machine.write("ab12", PROMPT)
		machine.write("cd34", PROMPT, SAID)
		sister = {"id": "child-ab12", "title": "Inventaire", "runner": "server", "child": "running", "session": "session-ab12"}
		mine = {"id": "c1", "title": "Tests", "runner": "server", "child": "", "session": "session-cd34", "account": "max"}
		await here.handle(decoded({"kind": "conversations", "conversations": [sister, mine]}))

		await here.handle(decoded({"kind": "stop", "conversation": "child-ab12"}))
		await eventually_async(lambda: typed == [terminal.ESCAPE], "Escape pressed in its terminal")
		# Asked of a conversation that is no sister session, neither reaches a terminal
		await here.handle(decoded({"kind": "stop", "conversation": "c1"}))
		await here.handle(decoded({"kind": "child_prompt", "conversation": "c1", "text": "Encore.", "images": []}))

		await here.handle(decoded({"kind": "promote", "conversation": "c1"}))
		[told] = await eventually_async(lambda: [each for each in hub.sent if each.get("state") == "made"], "the hub told it is one")
		assert (told["conversation"], told["session"], typed) == ("c1", "session-cd34", [terminal.ESCAPE])
		resumed = next(each for each in commands if each[:3] == ("--bg", "--resume", "session-cd34"))
		assert "--permission-mode" in resumed and resumed[3:5] == ("-n", "Tests")
		# What the transcript held then stays the hub's history
		assert made()["cd34"] == Made("c1", "session-cd34", lines=2)

		# A sister session whose job is gone, as a restart of the machine may leave it, starts again on its session for a message
		machine.write("ef56", PROMPT, SAID)
		gone = {"id": "child-ef56", "title": "Vieille", "runner": "server", "child": "done", "session": "session-ef56"}
		await here.handle(decoded({"kind": "conversation", **gone, "account": "max"}))
		await here.handle(decoded({"kind": "child_prompt", "conversation": "child-ef56", "text": "Reprends.", "images": []}))
		await eventually_async(lambda: any("Reprends." in text for text in typed), "the message typed into it")
		assert commands[-1][:5] == ("--bg", "--resume", "session-ef56", "-n", "Vieille")
		assert made()["ef56"] == Made("child-ef56", "session-ef56", lines=0)
		here.socket = None
		await eventually_async(lambda: not here.telling, "the runner to stop following them")

	asyncio.run(scenario())


def test_a_sister_session_goes_on_with_another_claude_account_of_its_machine_under_the_same_conversation(
	machine: Machine, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	pool = Pool([Account("max", machine.folder), Account("pro", tmp_path / "other")])
	machine.job("ab12", "done", time.time())
	machine.write("ab12", PROMPT, SAID)
	commands: list[tuple[str, ...]] = []

	def run(*arguments: str, env: dict[str, str], **_: object) -> subprocess.CompletedProcess[str]:
		commands.append((Path(env["CLAUDE_CONFIG_DIR"]).name, *arguments))
		if arguments[0] == "rm":
			shutil.rmtree(machine.folder / "jobs" / "ab12")
		return subprocess.CompletedProcess(arguments, 0, "backgrounded - ef56 - Inventaire", "")

	def listed(_pool: Pool, **_: object) -> dict[str, sister_jobs.Listed]:
		return {"ab12": sister_jobs.Listed(machine.folder, "Inventaire", waiting=False, awake=False)}

	monkeypatch.setattr(sister_jobs, "run", run)
	monkeypatch.setattr(sister_jobs, "listed", listed)
	with pytest.raises(sister_jobs.RefusedError, match="no such Claude account"):
		sisters.do(pool, "ab12", to_runner.Model(conversation="child-ab12", account="Fabien"))
	assert not commands

	# The model picked with the account is the one it starts with there, in a single start, with the hook that has it ask on the hub
	sisters.do(pool, "ab12", to_runner.Model(conversation="child-ab12", effort="low", account="pro"))
	settings = json.dumps(sister_asks.settings())
	assert commands == [
		("account", "stop", "ab12"), ("account", "rm", "ab12"),
		("other", "--bg", "--resume", "session-ab12", "--effort", "low", "--model", "claude-opus-5-6", "--settings", settings),
	]
	assert (tmp_path / "other" / "projects" / "-srv-site" / "session-ab12.jsonl").exists()
	assert made() == {"ef56": Made("child-ab12", "session-ab12", lines=0)}


def test_a_runner_follows_its_sister_sessions_once_connected_and_tells_their_background_commands(machine: Machine) -> None:
	result = {"type": "tool_result", "tool_use_id": "t1", "content": "started"}
	launched: JsonDict = {"type": "user", "message": {"content": [result]}, "toolUseResult": {"backgroundTaskId": "b1"}}

	def told(hub: Hub) -> list[JsonDict]:
		""" The messages that tell the sister session from its first step. """
		return [each for each in hub.sent if each["kind"] == "child" and not each.get("start")]

	async def scenario() -> None:
		hub = Hub()
		here = Runner("server", "sonnet", machine.pool())
		here.socket = hub
		await here.connected()
		machine.job("ab12", "working", time.time())
		machine.write("ab12", PROMPT, TOOL, launched)
		await here.handle(decoded({"kind": "copies", "held": {}}))
		await eventually_async(lambda: told(hub), "the sister session told")
		# The hub lists it to every runner, which then knows its session
		entry = {"id": "child-ab12", "title": "Inventaire", "runner": "server", "child": "running", "session": "session-ab12"}
		await here.handle(decoded({"kind": "conversation", **entry}))
		machine.write("ab12", SAID)
		[live] = await eventually_async(lambda: [event for event in hub.events() if event["kind"] == "live"], "how far its turn is")
		assert (live["conversation"], live["tokens"], live["tasks"]) == ("child-ab12", 12, 1)

		await eventually_async(lambda: any(each.get("start") == 2 for each in hub.sent), "its last text told")
		await here.handle(decoded({"kind": "deleted", "conversation": "child-ab12"}))
		[_, again] = await eventually_async(lambda: told(hub)[1:] and told(hub), "one at work to be told again")
		assert len(again["events"]) == 3
		here.socket = None
		await eventually_async(lambda: not here.telling, "the runner to stop following them")

	asyncio.run(scenario())

