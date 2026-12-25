""" What a sister session asks the user, read and answered on its machine: by the hook it is started with, or in its terminal. """
# Imports
import json
import os
import subprocess
import threading
from collections.abc import Callable
from pathlib import Path

import msgspec
import pytest
from stouputils.typing import JsonDict
from waiting import WAIT_S, eventually

from clairechan.claude_code import attached, background, terminal
from clairechan.conversations.accounts import Account, Pool
from clairechan.hub_protocol import sister_asks, sister_jobs, to_hub, to_runner
from clairechan.hub_protocol.sister_asks import Asks
from clairechan.runner import sisters

# Constants
WAITING: background.Row = background.Row("blocked", "s1", status="waiting")
BUSY: background.Row = background.Row("working", "s1", status="busy")
COMMAND: JsonDict = {"command": "touch a.txt"}
QUESTIONS: JsonDict = {"questions": [{"question": "Which one?", "options": [{"label": "Red"}, {"label": "Blue"}]}]}
PERMISSION: str = f" Do you want to proceed?\r\n {terminal.PROMPT} 1. Yes\r\n   2. No\r\n\r\n Esc to cancel"
WIDER: str = f" Would you like to proceed?\r\n {terminal.PROMPT} 1. Yes, and use auto mode\r\n   2. No\r\n\r\n Esc to cancel"


# Functions
def event_of(tool: str, tool_input: JsonDict, **fields: str) -> JsonDict:
	return {
		"hook_event_name": "PermissionRequest", "session_id": "s1", "transcript_path": "t",
		"tool_name": tool, "tool_input": tool_input, **fields,
	}


def leave(request: str, **fields: str) -> str:
	""" Leaves a request as the hook of a process that runs does, and gives its id. """
	sister_asks.FOLDER.mkdir(parents=True, exist_ok=True)
	request = f"{request}-{os.getpid()}"
	(sister_asks.FOLDER / f"{request}.json").write_text(json.dumps(event_of("Bash", COMMAND, **fields)), encoding="utf-8")
	return request


def requests(asked: list[to_hub.Asked] | None) -> list[str] | None:
	return None if asked is None else [each.request for each in asked]


@pytest.mark.parametrize(("tool", "tool_input", "allowed", "answers", "decided"), [
	("Bash", COMMAND, True, None, {"behavior": "allow", "updatedInput": COMMAND}),
	("Bash", COMMAND, False, None, {"behavior": "deny", "message": sister_asks.REFUSED}),
	("AskUserQuestion", QUESTIONS, True, {"Which one?": "Blue"}, {
		"behavior": "allow", "updatedInput": QUESTIONS | {"answers": {"Which one?": "Blue"}},
	}),
	("Bash", COMMAND, None, None, None),
])
def test_the_hook_of_a_sister_session_waits_for_the_user_s_answer_and_says_nothing_once_answered_in_the_terminal(
	*, tool: str, tool_input: JsonDict, allowed: bool | None, answers: dict[str, str] | None, decided: JsonDict | None,
) -> None:
	[matcher] = json.loads(json.dumps(sister_asks.settings()))["hooks"]["PermissionRequest"]
	[hook] = matcher["hooks"]
	command = [hook["command"], *hook["args"]]
	with subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE) as process:
		assert process.stdin and process.stdout
		process.stdin.write(json.dumps(event_of(tool, tool_input)).encode())
		process.stdin.close()
		asks = Asks("ab12", None)
		eventually(lambda: sister_asks.hooked("s1"), "the request of the hook")
		[asked] = asks.read(WAITING) or []
		assert asked.tool == tool

		if allowed is None:
			sister_asks.drop(asked.request)
		else:
			# A second answer, as from another device, changes nothing
			assert sister_asks.settle("s1", asked.request, allowed=allowed, answers=answers)
			sister_asks.settle("s1", asked.request, allowed=not allowed, answers=None)
		said = process.stdout.read()
		assert process.wait(WAIT_S) == 0
	assert (json.loads(said)["hookSpecificOutput"]["decision"] if said else None) == decided
	assert list(sister_asks.FOLDER.iterdir()) == []


def test_a_request_answered_in_the_terminal_is_dropped_while_that_of_an_agent_waits_on_as_the_session_works() -> None:
	asks = Asks("ab12", None)
	first, agent = leave("1"), leave("2", agent_id="a1")
	# A poll may fall before the session is told to wait
	assert requests(asks.read(BUSY)) == [first, agent]
	assert requests(asks.read(WAITING)) == [first, agent]
	# Two calls made together ask one after the other
	second = leave("3")
	assert requests(asks.read(WAITING)) == [first, agent, second]
	assert requests(asks.read(WAITING)) == [agent, second]
	asks.read(BUSY)
	assert requests(asks.read(BUSY)) == [agent]
	# A turn that is stopped takes its agents with it
	assert requests(asks.read(background.Row("blocked", "s1", status="idle"))) == []


def test_a_request_of_a_hook_stopped_with_its_session_or_of_another_session_is_not_told() -> None:
	leave("1", session_id="s2")
	# A process number Windows and Linux never give stands for a hook that was stopped
	stopped = sister_asks.FOLDER / f"2-{2**31 - 1}.json"
	stopped.write_text(json.dumps(event_of("Bash", COMMAND)), encoding="utf-8")
	assert Asks("ab12", None).read(BUSY) == []
	assert not stopped.exists()


@pytest.fixture
def pool(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Pool:
	""" The account of a sister session started without the hook, which waits in the dialog of its terminal. """
	monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path / "default"))
	monkeypatch.setattr(attached, "SUBMIT_S", 0)
	process = {"pid": os.getpid(), "sessionId": "s1", "status": "waiting", "statusUpdatedAt": 5, "jobId": "ab12"}
	job = {"state": "blocked", "sessionId": "s1", "updatedAt": "2026-01-01T00:00:00Z", "needs": "approve Bash: touch a.txt"}
	folder = tmp_path / "account"
	for file, content in ((folder / "sessions" / "1.json", process), (folder / "jobs" / "ab12" / "state.json", job)):
		file.parent.mkdir(parents=True)
		file.write_text(json.dumps(content), encoding="utf-8")
	return Pool([Account("max", folder)])


@pytest.fixture
def typed(monkeypatch: pytest.MonkeyPatch) -> Callable[[str], list[str]]:
	""" Shows a dialog in the session's terminal, and gives the keys typed there: `terminal.ESCAPE` leads back to the prompt box. """
	def show(dialog: str) -> list[str]:
		keys: list[str] = []

		class Terminal:
			def __init__(self) -> None:
				self.closed, self.written = threading.Event(), len(keys)

			def read(self, _size: int) -> str:
				if len(keys) > self.written or self.closed.wait(0.02):
					raise EOFError
				return "\x1b[2J\x1b[H" + (f"{terminal.RULE * 3}\r\n{terminal.PROMPT} " if terminal.ESCAPE in keys else dialog)

			def write(self, text: str) -> None:
				keys.append(text)

			def close(self, *, force: bool) -> None:
				self.closed.set()

		def spawn(*_: object, **__: object) -> Terminal:
			return Terminal()

		monkeypatch.setattr(attached, "spawn", spawn)
		return keys
	return show


def asked_by(pool: Pool) -> to_hub.Asked:
	""" What the session waits on, told once two polls saw the same dialog. """
	config = pool.configs[-1]
	asks, row = Asks("ab12", config), background.live(config)["ab12"]
	assert asks.read(row) is None
	[asked] = asks.read(row) or []
	return asked


def test_a_sister_session_without_the_hook_takes_the_answer_in_its_terminal(
	pool: Pool, typed: Callable[[str], list[str]],
) -> None:
	asked = asked_by(pool)
	assert (asked.tool, asked.input) == ("Bash", COMMAND)
	verdict = to_runner.Verdict(conversation="child-ab12", request=asked.request, allowed=True)

	keys = typed(PERMISSION)
	sisters.do(pool, "ab12", verdict)
	assert keys == ["1"]

	keys = typed(PERMISSION)
	sisters.do(pool, "ab12", msgspec.structs.replace(verdict, allowed=False))
	assert keys[0] == terminal.ESCAPE and sister_asks.in_words("Bash", allowed=False, answers=None) in "".join(keys[1:])

	keys = typed(PERMISSION)
	sisters.do(pool, "ab12", to_runner.Stop(conversation="child-ab12"))
	assert keys == [terminal.ESCAPE]


def test_an_answer_never_allows_more_than_the_call_it_was_given_for(
	pool: Pool, typed: Callable[[str], list[str]], monkeypatch: pytest.MonkeyPatch,
) -> None:
	# How long the terminal is given to show a plain "Yes", which it never does
	monkeypatch.setattr(attached, "ATTACH_S", 0.3)
	asked = asked_by(pool)
	keys = typed(WIDER)
	with pytest.raises(sister_jobs.RefusedError, match="give it in its terminal"):
		sister_jobs.answer("ab12", asked.request, pool, allowed=True, answers=None)

	assert keys == []

	keys = typed(PERMISSION)
	with pytest.raises(sister_jobs.RefusedError, match="does not wait on this request any more"):
		sister_jobs.answer("ab12", "another", pool, allowed=True, answers=None)
	assert keys == []

