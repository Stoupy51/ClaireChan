""" The ChatGPT and Claude sign-in boundary, Codex catalogs, questions and token accounting. """
import asyncio
import base64
import json
from pathlib import Path

import pytest

from clairechan.claude_code import Choice, stream
from clairechan.codex import protocol, rollout, settings
from clairechan.conversations.accounts import Account, Pool
from clairechan.engines.codex_process import CodexProcess, account_list
from clairechan.engines.sign_in import challenge, register
from clairechan.hub_protocol.shell_tasks import Live, Planned
from clairechan.hub_protocol.to_hub import Tool, Usage


def test_a_login_keeps_the_implicit_default_and_never_replaces_an_existing_account(tmp_path: Path) -> None:
	path = tmp_path / "accounts.toml"
	pool = Pool.load(path)
	account = Account("plus", tmp_path / "plus", engine="codex")
	register(pool, account, path)
	assert Pool.load(path).accounts == pool.accounts == [Account("default"), account]
	before = path.read_bytes()
	with pytest.raises(ValueError):
		register(pool, account, path)
	assert path.read_bytes() == before


def test_the_login_challenge_exposes_only_the_provider_link_and_device_code() -> None:
	url = "https://auth.openai.com/codex/device"
	assert challenge(f"Visit {url}\nABCD-EFGHJ\nprivate diagnostic", "codex") == (url, "ABCD-EFGHJ")
	assert challenge("https://auth.openai.com.untrusted.example/ ABCD-EFGHJ", "codex") == ("", "")
	assert challenge("Open https://claude.ai/oauth/authorize?state=hello", "claude") == (
		"https://claude.ai/oauth/authorize?state=hello", "",
	)


def test_an_empty_or_partial_cache_still_selects_codex_without_showing_claude(tmp_path: Path) -> None:
	pool = Pool([Account("claude"), Account("plus", tmp_path, engine="codex")])
	assert account_list(pool).models == {"plus": []}
	cache = tmp_path / "models_cache.json"
	cache.write_text("{", encoding="utf-8")
	assert account_list(pool).models == {"plus": []}
	cache.write_text('{"models":[{"visibility":"list","slug":"gpt-6.3-astra"},{"visibility":"hide","slug":"x"}]}', encoding="utf-8")
	assert account_list(pool).models == {"plus": ["gpt-6.3-astra"]}
	assert pool.find("plus").sister_model("gpt-6-astra") == "gpt-6-astra"
	assert pool.models == ("opus", "sonnet", "fable", "haiku", "gpt-6.3-astra")
	assert Pool([pool.accounts[1]]).models == ("gpt-6.3-astra",)
	assert pool.for_model("plus", "claude-fable-5-2").name == "claude"
	assert pool.for_model("claude", "gpt-6.3-astra").name == "plus"
	assert Choice.offered("gpt-6.3-astra", "", "never").options("opus") == ["--model", "opus"]


def test_a_codex_thread_gets_the_hubs_tools_its_machine_relays_without_asking_for_each_call(tmp_path: Path) -> None:
	async def ignore(_agent: object, _event: object) -> None:
		pass

	relayed = {"maps": {"type": "http", "url": "http://127.0.0.1:9/secret"}}
	process = CodexProcess("c", "", Account("plus", tmp_path, engine="codex"), "server", ignore, str(tmp_path), relayed)
	config = process.parameters()["config"]
	assert isinstance(config, dict)
	assert config["mcp_servers"]["maps"] == {"url": "http://127.0.0.1:9/secret", "default_tools_approval_mode": "approve"}


def test_a_codex_thread_is_given_what_a_claude_session_loads_once(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	config = tmp_path / ".claude"
	files = {
		"CLAUDE.md": "Use tabs.", "rules/python.md": "Type everything.", "memory/MEMORY.md": "- [Cache](cache.md)\n" * 300,
		"skills/pixel-art/SKILL.md": "---\nname: pixel-art\ndescription: Draw textures.\n---\nSteps",
	}
	for name, text in files.items():
		(config / name).parent.mkdir(parents=True, exist_ok=True)
		(config / name).write_text(text, encoding="utf-8")
	(tmp_path / "project" / "CLAUDE.md").parent.mkdir()
	(tmp_path / "project" / "CLAUDE.md").write_text("Project rules.", encoding="utf-8")
	monkeypatch.setattr(settings, "CONFIG", config)

	given = settings.guidance(tmp_path, tmp_path / "project", "Be Claire.")
	assert given.count("Use tabs.") == given.count("Type everything.") == 1
	assert given.endswith(f"- pixel-art: Draw textures. ({config / 'skills' / 'pixel-art' / 'SKILL.md'})")
	assert given.count("- [Cache](cache.md)") == settings.MEMORY_LINES
	assert "Project rules." not in given
	assert settings.overrides(tmp_path, {}, [])["project_doc_fallback_filenames"] == ["CLAUDE.md"]

	# Codex reads the AGENTS.md of its home itself
	(tmp_path / "AGENTS.md").hardlink_to(config / "CLAUDE.md")
	linked = settings.guidance(tmp_path, tmp_path / "project", "Be Claire.")
	assert "Use tabs." not in linked and "Type everything." in linked


def test_codex_bounds_tool_history_unless_the_account_sets_its_own_budget(tmp_path: Path) -> None:
	assert settings.overrides(tmp_path, {}, [])["tool_output_token_limit"] == 4096
	(tmp_path / "config.toml").write_text(
		"tool_output_token_limit = 8000\nmodel_auto_compact_token_limit = 160000\n", encoding="utf-8",
	)
	assert not {"tool_output_token_limit", "model_auto_compact_token_limit"}.intersection(settings.overrides(tmp_path, {}, []))


def test_quota_never_overrides_the_current_or_explicit_provider() -> None:
	pool = Pool([Account("claude"), Account("plus", engine="codex")])
	for current, other, model in (("plus", "claude", "gpt-6.3-astra"), ("claude", "plus", "opus")):
		pool.update(current, {"week": 1.0}, {}, allowed=True)
		assert pool.for_model(current, "").name == pool.for_model(other, model).name == current
		pool.update(current, {}, {}, allowed=True)


def test_plan_labels_follow_the_local_login_without_renaming_accounts(tmp_path: Path) -> None:
	pool = Pool([Account("default", tmp_path), Account("work", tmp_path, engine="codex")])
	(tmp_path / ".credentials.json").write_text('{"claudeAiOauth":{"subscriptionType":"max"}}')
	auth = tmp_path / "auth.json"
	auth.write_text('{"tokens":{"id_token":"incomplete"}}')
	assert account_list(pool).labels == {"default": "Claude Max"}

	for plan in ("plus", "business"):
		claims = {"https://api.openai.com/auth": {"chatgpt_plan_type": plan}}
		payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
		auth.write_text(json.dumps({"tokens": {"id_token": f"header.{payload}.signature"}}))
		assert account_list(pool).labels == {"default": "Claude Max", "work": f"ChatGPT {plan.title()}"}


def test_codex_questions_round_trip_the_hub_selection_by_id() -> None:
	question = {"id": "colour", "question": "Choose", "header": "Colour", "options": [{"label": "Blue"}]}
	request = {"id": 8, "method": "item/tool/requestUserInput", "params": {"questions": [question]}}
	asked = protocol.read(json.dumps(request))[0]
	assert isinstance(asked, stream.Asked) and asked.tool == "AskUserQuestion"
	reply = protocol.answers(8, asked.input | {"answers": {"Choose": "Blue"}}, allowed=True)
	assert json.loads(reply)["result"]["answers"] == {"colour": {"answers": ["Blue"]}}


def test_codex_reports_the_context_and_step_usage_separately() -> None:
	last = {"totalTokens": 120, "inputTokens": 100, "cachedInputTokens": 60, "outputTokens": 20}
	events = protocol.notified("thread/tokenUsage/updated", {"tokenUsage": {"last": last, "modelContextWindow": 5000}})
	assert events[-1] == protocol.Tokens(100, 60, 20)


def test_codex_tells_its_plan_as_the_steps_of_its_turn(tmp_path: Path) -> None:
	told: list[object] = []

	async def capture(_agent: object, event: object) -> None:
		told.append(event)

	async def scenario() -> None:
		process = CodexProcess("c", "", Account("plus", tmp_path, engine="codex"), "pc", capture, str(tmp_path))
		plan = {"plan": [{"step": "Write the tests", "status": "inProgress"}, {"step": "Run them", "status": "pending"}]}
		for message in protocol.read(json.dumps({"method": "turn/plan/updated", "params": plan})):
			await process.on_message(message)

	asyncio.run(scenario())
	steps = [Planned(subject="Write the tests", status="in_progress"), Planned(subject="Run them", status="pending")]
	assert told == [Live(tokens=0, tasks=0, plan=steps)]


def test_codex_counts_each_response_once_including_compaction(tmp_path: Path) -> None:
	told: list[Usage] = []

	async def capture(_agent: object, event: object) -> None:
		if isinstance(event, Usage):
			told.append(event)

	async def scenario() -> None:
		process = CodexProcess("c", "", Account("plus", tmp_path, engine="codex"), "pc", capture, str(tmp_path))
		process.rollout = tmp_path / "rollout.jsonl"
		process.offset = 0
		await process.on_message(protocol.Begun("turn"))
		with process.rollout.open("w", encoding="utf-8") as file:
			for turn, response in (("other", "old"), ("turn", "one"), ("turn", "one"), ("turn", "compact")):
				usage = {"input_tokens": 1000, "cached_input_tokens": 900, "output_tokens": 40}
				record = {"turn_id": turn, "response_id": response, "usage": usage}
				print(json.dumps({"type": "token_usage_record", "payload": record}), file=file)
		for _ in range(3):
			await process.on_message(protocol.Tokens(1000, 900, 40))
		await process.on_message(stream.Finished(failed=False, text="OK"))

	asyncio.run(scenario())
	turn, = told
	assert (turn.input, turn.cache_read, turn.output, turn.steps) == (200, 1800, 80, 2)


def test_codex_calls_skip_history_and_outputs_and_wait_for_a_whole_line(tmp_path: Path) -> None:
	path = tmp_path / "rollout.jsonl"
	call = {"type": "custom_tool_call", "name": "exec", "input": "await run('git status')"}
	row = json.dumps({"type": "response_item", "payload": call}).encode()
	path.write_bytes(row + b"\n")
	offset, history = rollout.activity(path, None, "turn")
	assert not history
	with path.open("ab") as file:
		file.write(json.dumps({"type": "response_item", "payload": call | {"type": "custom_tool_call_output"}}).encode() + b"\n")
		file.write(row)
	offset, pending = rollout.activity(path, offset, "turn")
	assert not pending
	with path.open("ab") as file:
		file.write(b"\n")
	offset, sources = rollout.activity(path, offset, "turn")
	assert sources == [call["input"]]
	assert rollout.activity(path, offset, "turn") == (offset, [])


def test_codex_reports_reads_and_counts_only_applied_edits() -> None:
	read = {"type": "read", "path": "tests/example.py"}
	command = "Get-Content tests/example.py"
	assert protocol.item({"type": "commandExecution", "command": command, "commandActions": [read]}) == [
		Tool(tool="Read", input={"file_path": read["path"], "command": command}),
	]
	diff = "--- a/x\n+++ b/x\n@@ -1 +1,2 @@\n-a\n+b\n+c\n"
	change = {"path": "x", "kind": {"type": "update"}, "diff": diff}
	assert protocol.item({"type": "fileChange", "changes": [change], "status": "declined"}) == []
	assert protocol.item({"type": "fileChange", "changes": [change], "status": "completed"}) == [
		Tool(tool="Edit", input={"file_path": "x"}, added=2, removed=1),
	]

