""" What an agent on a runner does in either engine: it names itself to its listener, stops telling once closed and starts once. """
# Imports
import asyncio
import os
import sys
from pathlib import Path

import psutil
import pytest
from hub_clients import decoded
from test_runner import FAKE_CLAUDE, FAKE_CODEX, WAIT_S, Hub
from waiting import eventually_async

import clairechan.engines.codex_process as codex_module
import clairechan.engines.engine as engine_module
import clairechan.engines.process as process_module
from clairechan.claude_code import peers, stream
from clairechan.conversations.accounts import Account, Pool
from clairechan.hub_protocol import to_hub
from clairechan.runner.client import Runner


# Classes
class Echo(engine_module.Engine[str]):
	""" An agent that tells the listener each line it writes as a text. """
	name = "echo"

	def parse(self, line: str) -> list[str]:
		return [line.strip()]

	async def on_message(self, message: str) -> None:
		await self.report(to_hub.Said(text=message))


# Functions
def test_an_agent_names_itself_to_its_listener(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	told: list[tuple[engine_module.Engine[stream.Event], engine_module.Told]] = []

	async def listener(engine: engine_module.Engine[stream.Event], event: engine_module.Told) -> None:
		told.append((engine, event))

	async def scenario() -> None:
		agent = process_module.Process("c1", "", Account("perso", tmp_path / "config"), listener, [], dict(os.environ))
		await agent.send("bonjour")
		await eventually_async(lambda: any(isinstance(event, to_hub.Reply) for _engine, event in told), "the reply", WAIT_S)
		assert all(engine is agent for engine, _event in told)
		await agent.close()

	asyncio.run(scenario())


def test_a_process_starts_claude_code_with_the_options_and_environment_its_host_gives(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	program = (
		"import json, os, sys; sys.stdin.readline(); result = os.environ['MARK'] + ' ' + ' '.join(sys.argv[1:]); "
		"print(json.dumps({'type': 'result', 'is_error': False, 'result': result}), flush=True); sys.stdin.read()"
	)
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, "-c", program))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	replies: list[str] = []

	async def listener(_engine: engine_module.Engine[stream.Event], event: engine_module.Told) -> None:
		if isinstance(event, to_hub.Reply):
			replies.append(event.text)

	async def scenario() -> None:
		account = Account("perso", tmp_path / "config")
		agent = process_module.Process("c1", "", account, listener, ["--mine", "value"], {**os.environ, "MARK": "given"})
		await agent.send("bonjour")
		await eventually_async(lambda: replies, "the reply", WAIT_S)
		await agent.close()

	asyncio.run(scenario())
	assert replies == ["given " + " ".join([*stream.OPTIONS, peers.REPLAY, "--mine", "value", "--session-id", "c1"])]


@pytest.mark.skipif(sys.platform != "win32", reason="idle priority is a Windows process class")
def test_an_idle_agent_and_the_programs_it_starts_run_at_idle_priority(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	child = "import psutil; print(int(psutil.Process().nice()))"
	program = (
		f"import subprocess, sys; run = subprocess.run([sys.executable, '-c', {child!r}], capture_output=True, text=True); "
		"print(run.stdout.strip(), flush=True); sys.stdin.read()"
	)
	said: list[str] = []

	async def listener(_engine: engine_module.Engine[str], event: engine_module.Told) -> None:
		assert isinstance(event, to_hub.Said)
		said.append(event.text)

	async def scenario() -> None:
		agent = Echo("c1", "", Account("perso"), listener)
		agent.idle = True
		await agent.launch((sys.executable, "-c", program), dict(os.environ), errors=False)
		await eventually_async(lambda: said, "the priority", WAIT_S)
		await agent.close()

	asyncio.run(scenario())
	assert said == [str(int(psutil.IDLE_PRIORITY_CLASS))]


def test_a_closed_agent_tells_its_listener_nothing_of_the_lines_it_already_wrote(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")
	program = "import sys; print('one'); print('two', flush=True); sys.stdin.read()"
	said: list[str] = []

	async def listener(engine: engine_module.Engine[str], event: engine_module.Told) -> None:
		assert isinstance(event, to_hub.Said)
		said.append(event.text)
		await engine.close()

	async def scenario() -> None:
		agent = Echo("c1", "", Account("perso"), listener)
		await agent.launch((sys.executable, "-c", program), dict(os.environ), errors=False)
		async with asyncio.timeout(WAIT_S):
			await asyncio.gather(*agent.readers)

	asyncio.run(scenario())
	assert said == ["one"]


def test_prompts_that_come_together_start_one_agent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(process_module, "COMMAND", (sys.executable, str(FAKE_CLAUDE), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	async def scenario() -> None:
		hub = Hub()
		runner = Runner("pc", "sonnet", Pool([Account("perso", tmp_path / "config")]))
		runner.socket = hub
		prompts = [decoded({"kind": "prompt", "conversation": "c1", "text": text}) for text in ("un", "deux")]
		await asyncio.gather(*(runner.handle(prompt) for prompt in prompts))
		await eventually_async(lambda: hub.types().count("reply") == 2, "both replies", WAIT_S)
		await runner.close()

	asyncio.run(scenario())
	assert len((tmp_path / "seen.argv").read_text(encoding="utf-8").splitlines()) == 1


def test_a_codex_accounts_plan_limits_are_read_without_any_conversation(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, str(FAKE_CODEX), str(tmp_path / "seen.jsonl")))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	limits = asyncio.run(codex_module.plan_limits(Account("plus", tmp_path / "codex", engine="codex")))

	assert limits == to_hub.Limits(used={"five_hour": 0.37}, allowed=True, account="plus", resets={"five_hour": 1800000000})


def test_what_a_codex_session_runs_loads_numpy_with_one_thread(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	program = (
		"import os, runpy, sys; open(sys.argv[2], 'w').write(os.environ.get('OPENBLAS_NUM_THREADS', '')); "
		"runpy.run_path(sys.argv[3], run_name='__main__')"
	)
	told = tmp_path / "threads"
	monkeypatch.delenv("OPENBLAS_NUM_THREADS", raising=False)
	monkeypatch.setattr(codex_module, "COMMAND", (sys.executable, "-c", program, str(tmp_path / "seen"), str(told), str(FAKE_CODEX)))
	monkeypatch.setattr(engine_module, "HOME", tmp_path / "home")

	asyncio.run(codex_module.plan_limits(Account("plus", tmp_path / "codex", engine="codex")))

	assert told.read_text(encoding="utf-8") == "1"

