""" The account the user picks for a conversation on the hub: what its machine is told, and how `clairechan-runner` goes on there. """
# Imports
import asyncio
import base64
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from hub_clients import decoded, receive_until, runner
from stouputils.typing import JsonDict
from test_runner import FAKE_CLAUDE, FAKE_CODEX, Hub, replies, wait_for, wait_for_text
from waiting import eventually_async

import clairechan.engines.codex_process as codex_module
import clairechan.engines.engine as engine_module
import clairechan.engines.process as process_module
from clairechan.conversations.accounts import Account, Pool
from clairechan.hub.store import Conversation, Store
from clairechan.hub_protocol import to_hub
from clairechan.runner.client import Runner


# Functions
def test_an_account_picked_for_a_conversation_reaches_its_machine_and_its_prompts_with_the_model_kept_on_the_same_provider(
	store: Store, client: TestClient,
) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	store.save(Conversation(id="c1", title="Menu", runner="pc", session="s1", account="pro", model="opus", reviewer="user"))
	picture = store.keep_image("image/png", base64.b64encode(b"\x89PNG").decode())
	store.add_event("c1", "prompt", {"text": "Le menu.", "images": [picture]})
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({"kind": "accounts", "names": ["pro", "max", "plus"], "models": {"plus": ["gpt-6.3-astra"]}})
		while not receive_until(user, "accounts")["names"]:
			pass

		def pick(account: str) -> tuple[JsonDict, JsonDict]:
			""" What the machine is told of a pick, and what the phone is shown of it. """
			user.send_json({"kind": "model", "conversation": "c1", "model": "opus", "reviewer": "user", "account": account})
			return receive_until(on_pc, "model"), receive_until(user, "conversation")

		def prompt() -> JsonDict:
			""" What the machine is sent of a prompt, whose turn ends at once. """
			user.send_json({"kind": "prompt", "conversation": "c1", "text": "Encore."})
			sent = receive_until(on_pc, "prompt")
			receive_until(user, "conversation")
			on_pc.send_json({"kind": "event", "conversation": "c1", "event": {"kind": "reply", "text": "OK"}})
			receive_until(user, "event", "reply")
			return sent

		# Picking the account it already runs on holds it
		assert not prompt()["account_picked"]
		told, shown = pick("pro")
		assert (told["account"], shown["account"], shown["account_picked"], shown["model"]) == ("pro", "pro", True, "opus")
		assert prompt()["account_picked"]

		# Let go of during a turn, it is told at once
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range."})
		receive_until(on_pc, "prompt")
		receive_until(user, "conversation")
		user.send_json({"kind": "model", "conversation": "c1", "model": "opus", "reviewer": "user", "release": True})
		told, shown = receive_until(on_pc, "model"), receive_until(user, "conversation")
		assert (told["release"], told["model"], shown["account"], shown["account_picked"]) == (True, "opus", "pro", False)
		on_pc.send_json({"kind": "event", "conversation": "c1", "event": {"kind": "reply", "text": "OK"}})
		receive_until(user, "event", "reply")
		assert not prompt()["account_picked"]

		told, shown = pick("max")
		assert (told["account"], shown["account"], shown["model"]) == ("max", "max", "opus")
		sent = prompt()
		assert (sent["account"], sent["session"], sent["model"], sent["images"]) == ("max", "s1", "opus", [])

		# ChatGPT runs none of Claude's models, and is given the pictures its new session lacks, once
		told, shown = pick("plus")
		assert (told["account"], told["model"], shown["account"], shown["model"]) == ("plus", "", "plus", "")
		sent = prompt()
		assert (sent["account"], sent["model"], len(sent["images"])) == ("plus", "", 1)
		assert prompt()["images"] == []

		# An account this machine does not have changes nothing
		told, shown = pick("elsewhere")
		assert (told["account"], shown["account"]) == ("", "plus")


def test_a_prompt_sent_after_an_account_was_picked_during_a_turn_waits_for_its_end(store: Store, client: TestClient) -> None:
	phone, pc = store.pair("phone", "client"), store.pair("pc", "runner")
	store.save(Conversation(id="c1", title="Menu", runner="pc", session="s1", account="pro"))
	with client.websocket_connect(f"/ws/client?token={phone}") as user, runner(client, pc) as on_pc:
		on_pc.send_json({"kind": "accounts", "names": ["pro", "max"]})
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Range."})
		receive_until(on_pc, "prompt")
		user.send_json({"kind": "model", "conversation": "c1", "account": "max"})
		assert receive_until(on_pc, "model")["account"] == "max"
		user.send_json({"kind": "prompt", "conversation": "c1", "text": "Encore."})
		receive_until(user, "queue")
		# The session that runs the turn names its own account, which does not undo the pick
		started = {"kind": "session", "session": "s1", "account": "pro"}
		for event in (started, {"kind": "said", "text": "Je range."}, {"kind": "reply", "text": "Rangé."}):
			on_pc.send_json({"kind": "event", "conversation": "c1", "event": event})
		assert receive_until(user, "event", "reply")["text"] == "Rangé."
		sent = receive_until(on_pc, "prompt")
		assert (sent["text"], sent["account"], sent["account_picked"]) == ("Encore.", "max", True)

		# The session it starts confirms the account, then another account tells that this one refused the turn
		for account, picked in (("max", True), ("pro", False)):
			session = {"kind": "session", "session": "s1", "account": account}
			for event in (session, {"kind": "reply", "text": "Fait."}):
				on_pc.send_json({"kind": "event", "conversation": "c1", "event": event})
			receive_until(user, "event", "reply")
			user.send_json({"kind": "prompt", "conversation": "c1", "text": "Encore."})
			sent = receive_until(on_pc, "prompt")
			assert (sent["account"], sent["account_picked"]) == (account, picked)


def test_a_conversation_of_the_server_leaves_an_account_picked_by_hand_only_once_it_refuses_a_turn(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "claude.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	transcript = tmp_path / "max" / "projects" / "site" / "fake.jsonl"
	transcript.parent.mkdir(parents=True)
	transcript.write_text("said on Max", encoding="utf-8")

	async def scenario() -> None:
		hub = Hub()
		prompt = {"kind": "prompt", "conversation": "c1", "session": "fake", "account": "max", "account_picked": True, "text": "Oui."}

		def started() -> Runner:
			""" The server's runner as it starts, then told by another conversation that Max is full. """
			runner = Runner("server", "", Pool([Account("pro", tmp_path / "pro"), Account("max", tmp_path / "max")]))
			runner.socket = hub
			runner.pool.update("max", {"five_hour": 1.0}, {}, allowed=False)
			return runner

		runner = started()
		await runner.handle(decoded(prompt | {"account_picked": False}))
		assert runner.processes["c1"].account.name == "pro"
		await wait_for(hub, "context")
		await runner.close()

		runner = started()
		await runner.handle(decoded(prompt))
		assert runner.processes["c1"].account.name == "max"
		await wait_for(hub, "context")

		await runner.handle(decoded(prompt | {"text": "limit"}))
		await wait_for_text(hub, "Done: Continue.")
		assert runner.processes["c1"].account.name == "pro"
		# Sent before the hub heard of the refusal, a prompt does not go back to the account
		await runner.handle(decoded(prompt | {"text": "Et la tête ?"}))
		await wait_for_text(hub, "Done: Et la tête ?")
		assert runner.processes["c1"].account.name == "pro"
		await wait_for(hub, "live")
		await runner.close()

	asyncio.run(scenario())


def test_a_conversation_of_the_server_leaves_a_full_account_once_the_user_lets_go_of_it(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "claude.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "", Pool([Account("pro", tmp_path / "pro"), Account("max", tmp_path / "max")]))
		runner.socket = hub
		await runner.handle(decoded({"kind": "model", "conversation": "c1", "account": "max"}))
		runner.pool.update("max", {"five_hour": 1.0}, {}, allowed=False)
		await runner.handle(decoded({"kind": "prompt", "conversation": "c1", "account": "max", "text": "Encore."}))
		assert runner.processes["c1"].account.name == "pro"
		await wait_for(hub, "context")
		await runner.close()

	asyncio.run(scenario())


def test_the_server_holds_the_account_a_conversation_runs_on_and_forgets_what_was_told_of_one_whose_limits_reset(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "claude.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	now = SimpleNamespace(time=lambda: 1_000)
	monkeypatch.setattr("clairechan.conversations.accounts.time", now)

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("server", "", Pool([Account("pro", tmp_path / "pro"), Account("max", tmp_path / "max")]))
		runner.socket = hub
		prompt = {"kind": "prompt", "conversation": "c1", "account": "max", "history": "User: Menu\n", "text": "Encore."}
		await runner.handle(decoded(prompt))
		await wait_for_text(hub, "Done: User: Menu")
		# The session that runs already knows what was said
		await runner.handle(decoded({"kind": "model", "conversation": "c1", "account": "max"}))
		await runner.handle(decoded(prompt | {"text": "Et la tête ?"}))
		await wait_for_text(hub, "Done: Et la tête ?")

		full = to_hub.Limits(used={"five_hour": 1.0}, allowed=False, account="max", resets={"five_hour": 2_000})
		await runner.tell(runner.processes["c1"], full)
		for conversation, clock, account in (("c2", 1_999, "pro"), ("c3", 2_000, "max")):
			now.time = lambda clock=clock: clock
			await runner.handle(decoded(prompt | {"conversation": conversation}))
			assert runner.processes[conversation].account.name == account
		# Told last, once per turn: two of the first conversation, then one of each other
		await eventually_async(lambda: hub.types().count("context") == 4, "the turns to end")
		await runner.close()

	asyncio.run(scenario())


def test_a_conversation_of_the_server_goes_on_with_the_account_picked_resumed_on_claude_and_told_its_history_on_chatgpt(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	seen = tmp_path / "claude.jsonl"
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(seen)))
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, str(FAKE_CODEX), str(tmp_path / "codex.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	transcript = tmp_path / "pro" / "projects" / "site" / "fake.jsonl"
	transcript.parent.mkdir(parents=True)
	transcript.write_text("said on Pro", encoding="utf-8")

	async def scenario() -> None:
		hub = Hub()
		accounts = [Account("pro", tmp_path / "pro"), Account("max", tmp_path / "max"), Account("plus", tmp_path, engine="codex")]
		runner = Runner("server", "", Pool(accounts))
		runner.socket = hub
		prompt = {"kind": "prompt", "conversation": "c1", "session": "fake", "history": "User: Menu\n", "text": "Encore."}

		async def replied(account: str) -> str:
			hub.sent.clear()
			await runner.handle(decoded(prompt | {"account": account, "account_picked": account != "pro"}))
			await wait_for(hub, "reply")
			assert runner.processes["c1"].account.name == account
			if account != "plus":
				await wait_for(hub, "context")
				await wait_for(hub, "live")
			return replies(hub)[-1]

		assert await replied("pro") == "Done: Encore."
		# The pick tries Max all the same, as what was told of its limits may be from before they reset
		runner.pool.update("max", {"five_hour": 1.0}, {}, allowed=False)
		await runner.handle(decoded({"kind": "model", "conversation": "c1", "account": "max"}))
		assert await replied("max") == "Done: Encore."
		assert (tmp_path / "max" / "projects" / "site" / "fake.jsonl").read_text(encoding="utf-8") == "said on Pro"

		await runner.handle(decoded({"kind": "model", "conversation": "c1", "account": "plus"}))
		assert await replied("plus") == "Codex: User: Menu\nEncore."
		await runner.close()

	asyncio.run(scenario())
	starts = [json.loads(line) for line in seen.with_suffix(".argv").read_text(encoding="utf-8").splitlines()]
	assert [argv[argv.index("--resume") + 1] for argv in starts] == ["fake", "fake"]

