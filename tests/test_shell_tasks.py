""" The background commands of a conversation, from the transcript of its session to the phone that reads their output. """
# Imports
import asyncio
import json
import math
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner, send
from stouputils.typing import JsonDict
from test_runner import FAKE_CLAUDE, Hub, wait_for

import clairechan.engines.engine as engine_module
import clairechan.engines.process as process_module
from clairechan.claude_code.shell_tasks import LOST, RUNNING, Work
from clairechan.conversations.accounts import Account, Pool
from clairechan.hub.server import Hub as HubServer
from clairechan.hub.store import Store
from clairechan.hub_protocol import shell_tasks, to_hub, to_runner
from clairechan.runner.client import Runner

# Constants
LONG_AGO, LATER = "2020-01-01T00:00:{:02}.000Z", "2099-01-01T00:00:{:02}.000Z"
""" The times of the rows of a session that ended, and of one the tests started, with their second. """


# Functions
def prompted(at: str = LATER) -> JsonDict:
	return {"type": "user", "message": {"role": "user", "content": "Go"}, "timestamp": at.format(0)}


def launched(task: str, command: str, folder: Path, at: str = LATER) -> list[JsonDict]:
	""" The rows Claude Code writes as a command goes to the background, its output in `<task>.output`. """
	call = {"type": "tool_use", "id": f"use-{task}", "name": "Bash", "input": {"command": command, "description": "Serve"}}
	said = {"type": "assistant", "timestamp": at.format(1)}
	usage = {"output_tokens": 400}
	return [
		said | {"message": {"id": f"m-{task}", "content": [{"type": "thinking", "thinking": ""}], "usage": usage}},
		said | {"message": {"id": f"m-{task}", "content": [call], "usage": usage}},
		{
			"type": "user", "timestamp": at.format(2), "cwd": str(folder),
			"message": {"role": "user", "content": [{"type": "tool_result", "tool_use_id": f"use-{task}", "content": "Running"}]},
			"toolUseResult": {"stdout": "", "backgroundTaskId": task, "backgroundOutputPath": str(folder / f"{task}.output")},
		},
	]


def ended(task: str, status: str, summary: str, at: str = LATER) -> JsonDict:
	notice = f"<task-id>{task}</task-id>\n<status>{status}</status>\n<summary>{summary}</summary>"
	content = f"<task-notification>\n{notice}\n</task-notification>"
	return {"type": "queue-operation", "operation": "enqueue", "timestamp": at.format(9), "content": content}


def write(transcript: Path, *rows: JsonDict) -> Path:
	""" Adds rows to a transcript, as Claude Code does. """
	transcript.parent.mkdir(parents=True, exist_ok=True)
	with transcript.open("a", encoding="utf-8") as file:
		file.writelines(f"{json.dumps(row)}\n" for row in rows)
	return transcript


def test_a_command_runs_until_its_notice_tells_its_status_exit_code_and_time(tmp_path: Path) -> None:
	transcript = write(tmp_path / "s1.jsonl", prompted(), *launched("b1", "npm run dev", tmp_path))
	work = Work(transcript)
	_tokens, [task] = work.read(0)
	assert (task.command, task.description, task.status, task.ended) == ("npm run dev", "Serve", RUNNING, 0)

	failed = ended("b1", "failed", 'Background command "Serve" failed with exit code 3')
	write(transcript, failed, *launched("b2", "sleep 9", tmp_path))
	_tokens, [task, other] = work.read(0)
	assert (task.status, task.code, task.ended - task.started) == ("failed", 3, 7)
	assert (other.id, other.status, other.code) == ("b2", RUNNING, None)


def test_a_command_of_a_claude_code_that_stopped_before_telling_its_end_is_not_shown_as_running(tmp_path: Path) -> None:
	transcript = write(tmp_path / "s1.jsonl", *launched("b1", "npm run dev", tmp_path, LONG_AGO), *launched("b2", "sleep 9", tmp_path))
	work = Work(transcript)
	started = 1_600_000_000
	assert [task.status for task in work.read(started)[1]] == [LOST, RUNNING]
	assert [task.status for task in work.read(math.inf)[1]] == [LOST, LOST]


def test_the_tokens_of_a_turn_count_each_message_once_and_start_over_with_the_next_prompt(tmp_path: Path) -> None:
	transcript = write(tmp_path / "s1.jsonl", prompted(), *launched("b1", "a", tmp_path), *launched("b2", "b", tmp_path))
	assert shell_tasks.live(transcript, 0) == shell_tasks.Live(tokens=800, tasks=2)
	write(transcript, ended("b1", "completed", "Done"), prompted())
	assert shell_tasks.live(transcript, 0) == shell_tasks.Live(tokens=0, tasks=1)


def queued(operation: str, text: str, second: int) -> JsonDict:
	return {"type": "queue-operation", "operation": operation, "timestamp": LATER.format(second), "content": text}


def test_a_prompt_sent_during_a_turn_waits_until_claude_code_reads_it_in_the_turn_or_starts_one_with_it(tmp_path: Path) -> None:
	def waiting(*rows: JsonDict, since: float = 0) -> list[str]:
		return shell_tasks.live(write(tmp_path / "s1.jsonl", *rows), since).waiting

	peer: JsonDict = {"type": "user", "message": {"content": "From another session"}, "origin": {"kind": "peer"}}
	summary: JsonDict = {"type": "user", "message": {"content": "This session is being continued"}, "isCompactSummary": True}
	sent = [queued("enqueue", text, second) for second, text in enumerate(("One", "/compact", "Two"), 1)]
	assert waiting(prompted(), *sent) == ["One", "Two"]
	assert waiting(queued("remove", "One", 4)) == ["Two"]
	assert waiting(peer, summary, ended("b1", "completed", "Done")) == ["Two"]
	assert waiting(since=math.inf) == []

	dequeued: JsonDict = {"type": "queue-operation", "operation": "dequeue"}
	pasted = '\n\n<pasted_content id="7f">\nTwo\n</pasted_content id="7f">\n'
	assert waiting(dequeued, {"type": "user", "message": {"content": [{"type": "text", "text": pasted}]}}) == []
	# The Claude Code that kept it stopped before reading it
	assert waiting(queued("enqueue", "Lost", 5), prompted()) == []


def test_a_turn_tells_the_list_its_session_keeps_in_the_order_it_made_it(tmp_path: Path) -> None:
	tasks = tmp_path / "tasks" / "s1"
	tasks.mkdir(parents=True)
	for number, status in ((10, "pending"), (2, "in_progress")):
		task: JsonDict = {"id": str(number), "subject": f"Step {number}", "activeForm": f"Doing {number}", "status": status}
		(tasks / f"{number}.json").write_text(json.dumps(task), encoding="utf-8")
	(tasks / ".lock").touch()

	# A session keeps its list before its first turn wrote a transcript
	told = shell_tasks.live(tmp_path / "projects" / "D--site" / "s1.jsonl", 0)
	assert [(step.subject, step.status, step.doing) for step in told.plan] == [
		("Step 2", "in_progress", "Doing 2"), ("Step 10", "pending", "Doing 10"),
	]


def test_a_command_is_served_with_its_output_and_the_end_of_the_file_it_redirects_to_and_nothing_else(tmp_path: Path) -> None:
	transcript = write(tmp_path / "s1.jsonl", *launched("b1", "make > build.log 2>&1", tmp_path), *launched("b2", "ls", tmp_path))
	(tmp_path / "b1.output").write_text("[exited with code 0]", encoding="utf-8")
	(tmp_path / "build.log").write_bytes(b"x" * 50 + b"y" * shell_tasks.OUTPUT_BYTES)
	secret = tmp_path / "secret.txt"
	secret.write_text("private", encoding="utf-8")

	def files_of(task: str) -> list[tuple[str, int, int]]:
		answer = shell_tasks.answer(to_runner.Tasks(conversation="c1", request="r1", task=task), transcript, 0)
		assert [each.id for each in answer.tasks] == ["b1", "b2"]
		return [(Path(file.path).name, len(file.text), file.skipped) for file in answer.files]

	assert files_of("b1") == [("b1.output", 20, 0), ("build.log", shell_tasks.OUTPUT_BYTES, 50)]
	assert files_of("b2") == files_of("") == files_of(str(secret)) == []


def test_a_phone_reads_the_commands_of_a_conversation_from_the_machine_that_holds_it(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	conversation = store.create("Le site")
	conversation.runner = "pc"
	store.save(conversation)
	address, headers = f"/api/conversations/{conversation.id}/tasks?task=b1", {"Authorization": f"Bearer {phone}"}
	assert client.get(address).status_code == 401
	assert client.get(address, headers=headers).status_code == 503

	with ThreadPoolExecutor() as pool, runner(client, pc) as on_pc:
		reading = pool.submit(client.get, address, headers=headers)
		asked = receive_until(on_pc, "tasks")
		assert (asked["conversation"], asked["task"]) == (conversation.id, "b1")
		task = shell_tasks.Task(id="b1", command="ls", description="", started=1.0, ended=0.0, status="running", code=None)
		file = shell_tasks.File(path="b1.output", text="one\n", skipped=0)
		send(on_pc, to_hub.Tasks(request=asked["request"], tasks=[task], files=[file]))
		told = reading.result(timeout=20).json()
	assert [each["command"] for each in told["tasks"]] == ["ls"]
	assert told["files"] == [{"path": "b1.output", "text": "one\n", "skipped": 0}]


def test_how_far_a_turn_is_reaches_the_phones_as_it_changes_and_as_they_connect_and_is_not_kept(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	conversation = store.create("Le site")
	conversation.runner = "pc"
	store.save(conversation)
	live = {"kind": "live", "tokens": 4200, "tasks": 1}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		send(on_pc, to_hub.Event(conversation=conversation.id, event=to_hub.Live(tokens=4200, tasks=1)))
		assert receive_until(user, "event", "live") == live
		with client.websocket_connect(f"/ws/client?token={phone}") as other:
			assert receive_until(other, "hello")["live"] == {conversation.id: live}
	assert store.events(conversation.id) == []


def test_a_runner_works_while_it_runs_a_turn_or_a_command_left_in_the_background(store: Store, client: TestClient) -> None:
	""" What the hub's updates wait for on the server, the turns of the PC going on through a restart of the hub. """
	assert isinstance(client.app, FastAPI)
	hub = client.app.state.hub
	assert isinstance(hub, HubServer)
	phone, pc, server = store.pair("phone", "client"), store.pair("pc", "runner"), store.pair("server", "runner")

	def working() -> bool:
		return asyncio.run_coroutine_threadsafe(hub.working("server"), hub.loop).result(timeout=20)

	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		user.send_json({"kind": "prompt", "conversation": "", "text": "Range le PC.", "runner": "pc"})
		on_the_pc = receive_until(on_pc, "prompt")["conversation"]
		send(on_pc, to_hub.Event(conversation=on_the_pc, event=to_hub.Live(tokens=0, tasks=1)))
		receive_until(user, "event", "live")
		assert not working()

		with runner(client, server) as on_server:
			user.send_json({"kind": "prompt", "conversation": "", "text": "Range le serveur.", "runner": "server"})
			conversation = receive_until(on_server, "prompt")["conversation"]
			assert working()
			send(on_server, to_hub.Event(conversation=conversation, event=to_hub.Live(tokens=10, tasks=1)))
			send(on_server, to_hub.Event(conversation=conversation, event=to_hub.Reply(text="Lancé.")))
			receive_until(user, "event", "reply")
			assert working()
			send(on_server, to_hub.Event(conversation=conversation, event=to_hub.Live(tokens=0, tasks=0)))
			receive_until(user, "event", "live")
			assert not working()
			# A sister session, which may work for days, holds no update back
			send(on_server, to_hub.Child(conversation="child-ab12", title="Inventaire", state="running", session="s1"))
			send(on_server, to_hub.Event(conversation="child-ab12", event=to_hub.Live(tokens=0, tasks=1)))
			receive_until(user, "event", "live")
			assert not working()
			send(on_server, to_hub.Event(conversation=conversation, event=to_hub.Live(tokens=0, tasks=1)))
			receive_until(user, "event", "live")
			assert working()

		while "server" in receive_until(user, "runners")["runners"]:
			pass
		assert not working(), "a runner that went away left its commands with it"


def test_a_turn_on_a_runner_goes_on_without_the_command_left_to_run(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		told = Runner("pc", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		told.socket = hub
		await told.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "work"}))
		await wait_for(hub, "session")
		await told.handle(decoded({"kind": "background", "conversation": "c1"}))
		assert (await wait_for(hub, "reply"))["text"] == "Went on."
		await wait_for(hub, "place")
		await wait_for(hub, "context")
		await told.close()

	asyncio.run(scenario())


def test_a_runner_tells_how_far_its_turn_is_and_the_commands_it_runs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	monkeypatch.setattr(shell_tasks, "SETTLE_S", 0)
	# The session the fake Claude Code says it runs
	write(tmp_path / "config" / "projects" / "site" / "fake.jsonl", prompted(), *launched("b1", "npm run dev", tmp_path))

	async def scenario() -> None:
		hub = Hub()
		told = Runner("pc", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		told.socket = hub
		await told.handle(decoded({"kind": "prompt", "conversation": "c1", "text": "bonjour"}))
		live = await wait_for(hub, "live")
		assert (live["tokens"], live["tasks"]) == (400, 1)

		await told.handle(decoded({"kind": "tasks", "conversation": "c1", "request": "r1"}))
		answer = next(message for message in hub.sent if message["kind"] == "tasks")
		assert [(task["id"], task["status"]) for task in answer["tasks"]] == [("b1", "running")]
		# What the end of the turn sends, each from a thread of its own, so that it does not depend on how fast the test goes
		await wait_for(hub, "place")
		await wait_for(hub, "context")
		await told.close()

	asyncio.run(scenario())

