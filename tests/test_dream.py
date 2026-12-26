""" The dream's tools, on a git repository made like the one of the shared memory. """
# Imports
import json
import os
import shutil
import subprocess
import sys
import time
from dataclasses import replace
from datetime import date
from pathlib import Path

import msgspec
import pytest
from stouputils.typing import JsonDict

from clairechan.conversations import accounts, registry
from clairechan.face.actions import find, route
from clairechan.face.actions.agents import children
from clairechan.face.actions.dream import load, memory as dream_memory, proposals, repair, rollouts, service as dream, transcripts
from clairechan.face.actions.report import Answer

# Constants
INDEX: str = "- [Cache](cache.md) - where the cache lives\n"
TESTS_MEMORY: list[JsonDict] = [
	{"path": "memory/tests.md", "content": "Run the tests with uv.\n"},
	{"path": "memory/MEMORY.md", "content": INDEX + "- [Tests](tests.md) - how to run them\n"},
]
""" The files of a proposal that adds a memory and its line of the index. """


# Functions
@pytest.fixture(scope="session")
def committed(tmp_path_factory: pytest.TempPathFactory) -> Path:
	""" A repository made like the one of the shared memory, with one memory committed on `main`, copied by each test. """
	repository = tmp_path_factory.mktemp("committed") / "claude"
	(repository / "memory").mkdir(parents=True)
	(repository / ".gitattributes").write_text("* text=auto eol=lf\nmemory/MEMORY.md merge=union\n", encoding="utf-8", newline="\n")
	dream_memory.git(repository, "init", "-b", "main")
	dream_memory.git(repository, "config", "user.name", "Claire")
	dream_memory.git(repository, "config", "user.email", "claire@example.com")
	dream_memory.git(repository, "add", ".gitattributes")
	write_memory(repository / "memory", {"MEMORY.md": INDEX, "cache.md": "The cache lives on D:.\n"})
	return repository


@pytest.fixture
def memory(committed: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" The `memory` folder of a copy of that repository, which the dream's tools take for the shared one. """
	folders = {
		"REPO": tmp_path / "claude", "HOME": tmp_path / "dream", "DIGESTS": tmp_path / "dream" / "digests",
		"PROPOSALS": tmp_path / "dream_memory", "STATE": tmp_path / "dream.json", "PROJECTS": tmp_path / "projects",
		"SESSIONS": tmp_path / "codex" / "sessions", "SESSION_ID": tmp_path / "session_id", "JOURNAL": tmp_path / "load.jsonl",
	}
	for module in (dream_memory, dream, load, proposals, transcripts, rollouts):
		for name, folder in folders.items():
			if hasattr(module, name):
				monkeypatch.setattr(module, name, folder)
	shutil.copytree(committed, dream_memory.REPO)
	hooks = tmp_path / "hooks"
	hooks.mkdir()
	(hooks / "project_memory.py").write_text(
		"def project_tags(start):\n\treturn {'python'} if (start / 'pyproject.toml').is_file() else set()\n", encoding="utf-8",
	)
	monkeypatch.setattr(dream_memory, "HOOKS", hooks)
	dream_memory.hook.cache_clear()
	return dream_memory.REPO / "memory"


def write_memory(memory: Path, files: dict[str, str]) -> None:
	""" Writes memories and commits them on `main`, as a session and its Stop hook do. """
	for name, text in files.items():
		(memory / name).write_text(text, encoding="utf-8", newline="\n")
	dream_memory.git(memory, "add", "--all", ".")
	dream_memory.git(memory, "commit", "-m", "Update memory")


def propose(summary: str, files: list[JsonDict]) -> Answer:
	arguments = {"summary": summary, "reason": "Asked in 2 sessions", "sessions": "abc, def", "files": json.dumps(files)}
	return find("dream_propose").run(arguments)


def test_a_digest_holds_what_was_said_since_the_last_dream_and_nothing_claude_code_keeps_for_itself(memory: Path) -> None:
	said = {"cwd": "D:/repo", "timestamp": "2026-11-12T10:00:00Z"}
	session = dream.PROJECTS / "project" / "abc.jsonl"
	agent = dream.PROJECTS / "project" / "abc" / "subagents" / "agent-a1.jsonl"
	own = dream.PROJECTS / "dream" / "own.jsonl"
	for folder in (agent.parent, own.parent):
		folder.mkdir(parents=True)
	session.write_text(json.dumps({"type": "user", "message": {"content": "Hier"}, **said}) + "\n", encoding="utf-8", newline="\n")
	long_ago = time.time() - (dream.FIRST_DREAM_DAYS + 1) * 86400
	os.utime(session, (long_ago, long_ago))

	assert str(find("dream_digest").run({})).startswith("No digest file: 0.0 MB of transcripts read")
	find("dream_done").run({"problems": "0"})

	rows: list[JsonDict] = [
		{"type": "user", "message": {"content": "Lance les tests"}, **said},
		{"type": "user", "message": {"content": [{"type": "tool_result", "is_error": True, "content": "Exit code 1"}]}, **said},
		{"type": "api-request-blob", "message": {"content": "Lance les tests"}},
		{"type": "a-type-of-next-year", "text": "Lance les tests"},
		{"type": "ai-title", "aiTitle": "Tests"},
	]
	with session.open("a", encoding="utf-8", newline="\n") as file:
		file.write("".join(json.dumps(row) + "\n" for row in rows) + '{"type": "user", "mess')
	agent.write_text(json.dumps({"type": "user", "message": {"content": "Run pytest"}, **said}) + "\n", encoding="utf-8", newline="\n")
	agent.with_suffix(".meta.json").write_text(json.dumps({"description": "Run the tests"}), encoding="utf-8")
	asked = {
		"type": "user", "message": {"content": "Call dream_digest"}, "cwd": str(dream_memory.HOME),
		"timestamp": "2026-11-12T11:00:00Z",
	}
	own.write_text(json.dumps(asked) + "\n", encoding="utf-8", newline="\n")

	assert f"Digest file: {dream.DIGESTS / '1.md'}" in str(find("dream_digest").run({}))
	find("dream_done").run({"problems": "0"})
	assert (dream.DIGESTS / "1.md").read_text(encoding="utf-8") == (
		"## Session abc: Tests\nEngine: Claude Code\nProject: D:/repo\nFrom 2026-11-12T10:00:00Z to 2026-11-12T10:00:00Z\n"
		"USER: Lance les tests\nERROR: Exit code 1\n"
		"## Agent of session abc: Run the tests\nEngine: Claude Code\nProject: D:/repo\n"
		"From 2026-11-12T10:00:00Z to 2026-11-12T10:00:00Z\nUSER: Run pytest"
	)

	with session.open("a", encoding="utf-8", newline="\n") as file:
		file.write('age": {"content": "Et maintenant ?"}, "cwd": "D:/repo", "timestamp": "2026-11-12T12:00:00Z"}\n')
	find("dream_digest").run({})
	assert (dream.DIGESTS / "1.md").read_text(encoding="utf-8").endswith("to 2026-11-12T12:00:00Z\nUSER: Et maintenant ?")


def test_a_digest_reads_every_claude_account_and_a_conversation_that_changed_account_once(memory: Path, tmp_path: Path) -> None:
	accounts.FILE.write_text(f'[[account]]\nname = "max"\nconfig = "{(tmp_path / "max").as_posix()}"\n', encoding="utf-8")

	def said(text: str) -> str:
		return json.dumps({"type": "user", "message": {"content": text}, "cwd": "D:/repo", "timestamp": "T"}) + "\n"

	before = dream.PROJECTS / "project" / "abc.jsonl"
	before.parent.mkdir(parents=True)
	before.write_text(said("Hier"), encoding="utf-8", newline="\n")
	find("dream_digest").run({})
	find("dream_done").run({"problems": "0"})

	max_project = tmp_path / "max" / "projects" / "project"
	max_project.mkdir(parents=True)
	(max_project / "abc.jsonl").write_text(said("Hier") + said("Et sur Max ?"), encoding="utf-8", newline="\n")
	(max_project / "def.jsonl").write_text(said("Une soeur"), encoding="utf-8", newline="\n")
	find("dream_digest").run({})

	digest = (dream.DIGESTS / "1.md").read_text(encoding="utf-8")
	assert "Et sur Max ?" in digest
	assert "Une soeur" in digest
	assert "Hier" not in digest


def test_the_first_dream_reads_the_transcripts_written_in_its_last_days(memory: Path) -> None:
	session = dream.PROJECTS / "project" / "abc.jsonl"
	session.parent.mkdir(parents=True)
	said = {"type": "user", "message": {"content": "Hier"}, "cwd": "D:/repo", "timestamp": "2026-11-12T10:00:00Z"}
	session.write_text(json.dumps(said) + "\n", encoding="utf-8", newline="\n")

	find("dream_digest").run({})
	assert (dream.DIGESTS / "1.md").read_text(encoding="utf-8").endswith("USER: Hier")


def test_the_codex_sessions_are_read_from_their_own_first_dream_on_without_the_reviews_of_an_action(memory: Path) -> None:
	claude = dream.PROJECTS / "project" / "abc.jsonl"
	claude.parent.mkdir(parents=True)
	claude.write_text(json.dumps({"type": "user", "message": {"content": "Hier"}, "cwd": "D:/repo", "timestamp": "T"}) + "\n")
	find("dream_digest").run({})
	find("dream_done").run({"problems": "0"})

	day = rollouts.SESSIONS / "2026" / "11" / "12"
	day.mkdir(parents=True)
	command = {"type": "CommandExecution", "command": ["powershell.exe", "-Command", "uv run pytest"], "status": "failed"}
	steps: list[JsonDict] = [
		{"type": "UserMessage", "content": [{"type": "text", "text": "Lance les tests"}]},
		{"type": "Reasoning", "summary_text": []},
		{**command, "aggregated_output": "1 failed"},
		{"type": "AgentMessage", "content": [{"type": "Text", "text": "Un test échoue."}], "phase": "final_answer"},
	]
	for name, source in (("old", "vscode"), ("new", "vscode"), ("review", {"subagent": {"other": "guardian"}})):
		meta = {"type": "session_meta", "payload": {"id": name, "cwd": "D:/repo", "source": source}}
		events = [{"timestamp": "T", "type": "event_msg", "payload": {"type": "item_completed", "item": step}} for step in steps]
		(day / f"rollout-{name}.jsonl").write_text("".join(json.dumps(row) + "\n" for row in [meta, *events]), encoding="utf-8")
	long_ago = time.time() - (dream.FIRST_DREAM_DAYS + 1) * 86400
	os.utime(day / "rollout-old.jsonl", (long_ago, long_ago))
	(rollouts.SESSIONS.parent / "session_index.jsonl").write_text(json.dumps({"id": "new", "thread_name": "Tests"}) + "\n")

	find("dream_digest").run({})
	assert (dream.DIGESTS / "1.md").read_text(encoding="utf-8") == (
		"## Session new: Tests\nEngine: Codex (ChatGPT)\nProject: D:/repo\nFrom T to T\n"
		"USER: Lance les tests\nTOOL shell: uv run pytest\nERROR: 1 failed\nCODEX: Un test échoue."
	)


def test_each_pass_measures_the_tasks_corrections_and_errors_of_each_engine_against_the_pass_before(memory: Path) -> None:
	dream.STATE.write_text(json.dumps({"rejected": [{"commit": "c", "summary": "s", "reason": "r"}]}), encoding="utf-8")
	said = {"cwd": "D:/repo", "timestamp": "2026-12-14T10:00:00Z"}
	usage = {"input_tokens": 2, "cache_read_input_tokens": 1000, "cache_creation_input_tokens": 100, "output_tokens": 10}

	def reply(message_id: str, block: JsonDict) -> JsonDict:
		message = {"id": message_id, "model": "claude-opus-5-5", "usage": usage, "content": [block]}
		return {"type": "assistant", "message": message, **said}

	heredoc = {"type": "tool_use", "name": "Bash", "input": {"command": "cat > a.py <<'EOF'\nprint()\nEOF"}}
	failed = {"type": "tool_result", "is_error": True, "content": "Exit code 1"}
	claude: list[JsonDict] = [
		{"type": "user", "origin": {"kind": "human"}, "message": {"content": "Lance les tests"}, **said},
		reply("m1", {"type": "text", "text": "Je lance."}), reply("m1", heredoc),
		{"type": "user", "message": {"content": [failed]}, **said},
		{"type": "user", "toolDenialKind": "user-rejected", "message": {"content": [failed]}, **said},
		{"type": "user", "message": {"content": "/compact"}, **said},
		{"type": "user", "message": {"content": "The sister session Tests (abc) has finished its turn: read its rapport.md"}, **said},
		{"type": "user", "message": {"content": "Tu as oublié de push"}, **said},
		reply("m2", {"type": "text", "text": "Poussé."}),
	]
	session = dream.PROJECTS / "project" / "abc.jsonl"
	session.parent.mkdir(parents=True)
	session.write_text("".join(json.dumps(row) + "\n" for row in claude), encoding="utf-8", newline="\n")

	def event(payload: JsonDict) -> JsonDict:
		return {"timestamp": "T", "type": "event_msg", "payload": payload}

	def asked(text: str) -> JsonDict:
		return event({"type": "item_completed", "item": {"type": "UserMessage", "content": [{"type": "text", "text": text}]}})

	def total(read: int, fresh: int, output: int) -> JsonDict:
		used = {"input_tokens": read + fresh, "cached_input_tokens": read, "cache_write_input_tokens": 0, "output_tokens": output}
		return event({"type": "token_count", "info": {"total_token_usage": used}})

	command = {"type": "CommandExecution", "command": ["powershell.exe", "uv run pytest"], "status": "failed"}
	codex: list[JsonDict] = [
		{"type": "session_meta", "payload": {"id": "new", "cwd": "D:/repo", "source": "vscode"}},
		{"timestamp": "T", "type": "turn_context", "payload": {"model": "gpt-6.3-astra"}},
		asked("Lance les tests"), event({"type": "item_completed", "item": command}), total(400, 100, 20),
		event({"type": "turn_aborted", "reason": "interrupted"}), asked("Plutôt le build"), total(700, 200, 30),
	]
	rollout = rollouts.SESSIONS / "2026" / "12" / "14" / "rollout-new.jsonl"
	rollout.parent.mkdir(parents=True)
	rollout.write_text("".join(json.dumps(row) + "\n" for row in codex), encoding="utf-8")

	assert "Measures of this pass, the first one" in str(find("dream_digest").run({}))
	figures = {row["engine"]: row for row in json.loads(dream.STATE.read_text(encoding="utf-8"))["measures"]["figures"]}
	counted = ("tasks", "done", "corrections", "replies", "tool_calls", "errors", "shell_edits", "read", "input", "write", "output")
	assert {name: figures["Claude Code"][name] for name in counted} == {
		"tasks": 2, "done": 1, "corrections": 1, "replies": 2, "tool_calls": 1, "errors": 1, "shell_edits": 1,
		"read": 2000, "input": 4, "write": 200, "output": 20,
	}
	assert {name: figures["Codex"][name] for name in counted} == {
		"tasks": 2, "done": 1, "corrections": 1, "replies": 2, "tool_calls": 1, "errors": 1, "shell_edits": 0,
		"read": 700, "input": 200, "write": 0, "output": 30,
	}
	find("dream_done").run({"problems": "0"})

	with session.open("a", encoding="utf-8", newline="\n") as file:
		file.write(json.dumps({"type": "user", "message": {"content": "Merci, et le README ?"}, **said}) + "\n")
	answer = str(find("dream_digest").run({}))
	assert f"Measures of this pass, against {date.today().isoformat()}." in answer
	assert "| Tasks done | 1 of 2 | 1 of 1 |" in answer
	assert "| Corrections per 100 tasks | 50 (1) | 0 (0), -100 % |" in answer
	find("dream_done").run({"problems": "0"})
	assert len(json.loads(dream.STATE.read_text(encoding="utf-8"))["passes"]) == 2


def test_the_dream_is_told_what_loaded_the_computer_with_the_session_behind_it_until_it_is_done(memory: Path) -> None:
	at_rest = {
		1: load.Process("claude.exe", 0, 10, 5.0, load.GB), 2: load.Process("java.exe", 1, 20, 0.0, 2 * load.GB),
		3: load.Process("firefox.exe", 0, 5, 50.0, load.GB),
	}
	after = {**at_rest, 2: load.Process("java.exe", 1, 20, 120.0, 4 * load.GB), 4: load.Process("ffmpeg.exe", 2, 30, 30.0, 0)}
	with pytest.MonkeyPatch.context() as patch:
		patch.setattr(load, "session_of", {1: "MGS review"}.get)
		shares = load.heaviest(at_rest, after, 60.0)
	assert {(share.program, share.session): (share.cores, share.memory) for share in shares} == {
		("java.exe", "MGS review"): (2.0, 4.0), ("ffmpeg.exe", "MGS review"): (0.5, 0.0),
		("claude.exe", "MGS review"): (0.0, 1.0), ("firefox.exe", ""): (0.0, 1.0),
	}

	minutes = [load.Minute(at, busy, free, shares) for at, busy, free in ((0, 0.99, 3.0), (60, 0.7, 9.0))]
	load.JOURNAL.write_bytes(b"\n".join(msgspec.json.encode(minute) for minute in minutes))
	told = str(find("dream_digest").run({}))
	assert "Load: 2 loaded minutes, 1 with the processor full and 1 with less than 4 GB of memory free." in told
	assert "| java.exe | MGS review | 0.1 | 4.0 GB |" in told

	find("dream_done").run({"problems": "0"})
	assert "Load: 0 loaded minutes" in str(find("dream_digest").run({}))


@pytest.mark.parametrize(("given", "told"), [
	({"CLAUDE_CODE_SESSION_ID": "s1-0000-0000"}, "ClaireChan - Refonte"), ({"CLAUDE_CODE_SESSION_ID": "s2-0000-0000"}, "MGS review"),
	({"CODEX_THREAD_ID": "th1-0000-0000"}, "ClaireChan - Astra"), ({"CLAUDE_CODE_SESSION_ID": "s9-0000-0000"}, "s9-0000-"), ({}, ""),
])
def test_a_server_that_outlives_the_shell_and_the_session_that_started_it_is_noted_under_that_session(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch, given: dict[str, str], told: str,
) -> None:
	account = tmp_path / "account"
	(account / "jobs" / "ab12").mkdir(parents=True)
	job = {"state": "done", "sessionId": "s2-0000-0000", "updatedAt": "2026-12-24T10:00:00Z", "name": "MGS review"}
	(account / "jobs" / "ab12" / "state.json").write_text(json.dumps(job), encoding="utf-8")
	(tmp_path / "accounts.toml").write_text(f"[[account]]\nname = 'pro'\nconfig = '{account.as_posix()}'\n", encoding="utf-8")
	conversations = [
		{"id": "c1", "title": "Refonte", "session": "s1-0000-0000"}, {"id": "c2", "title": "Astra", "session": "th1-0000-0000"},
	]
	(tmp_path / "conversations.json").write_text(json.dumps({"focused": "c1", "conversations": conversations}), encoding="utf-8")
	monkeypatch.setattr(accounts, "FILE", tmp_path / "accounts.toml")
	monkeypatch.setattr(registry, "FILE", tmp_path / "conversations.json")

	plain = {name: value for name, value in os.environ.items() if name not in load.STARTERS}
	with subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE, env=plain | given) as server:
		# As once the shell that started it has ended
		orphan = replace(load.processes()[server.pid], parent=0)
		child = replace(orphan, parent=server.pid, born=orphan.born + 1, name="java.exe", memory=load.GB)
		shares = load.heaviest({}, {server.pid: orphan, -1: child}, 60.0)
		server.communicate(b"\n")
	assert {share.session for share in shares} == {told}


def test_a_dream_that_stops_before_it_is_done_leaves_its_transcripts_for_the_next_one(memory: Path) -> None:
	session = dream.PROJECTS / "project" / "abc.jsonl"
	session.parent.mkdir(parents=True)
	said = {"type": "user", "message": {"content": "Hier"}, "cwd": "D:/repo", "timestamp": "2026-11-12T10:00:00Z"}
	session.write_text(json.dumps(said) + "\n", encoding="utf-8", newline="\n")

	find("dream_digest").run({})
	assert "Digest file" in str(find("dream_digest").run({}))
	assert str(find("dream_done").run({"problems": "0"})).startswith("Done")
	assert "No digest file" in str(find("dream_digest").run({}))
	assert str(find("dream_done").run({"problems": "0"})).startswith("Done")
	assert str(find("dream_done").run({"problems": "0"})).startswith("Refused")


def test_a_proposal_is_a_commit_naming_its_sessions_and_never_leaves_the_memory_folder(memory: Path) -> None:
	find("dream_digest").run({})

	assert propose("Say how to run the tests", TESTS_MEMORY) == "Proposal 1 recorded."
	message = dream_memory.git(dream_memory.REPO, "log", "-1", "--format=%B", "dream").stdout.strip()
	assert message == "Say how to run the tests\n\nAsked in 2 sessions\n\nSessions: abc, def"
	assert not (memory / "tests.md").exists()

	hook: JsonDict = {"path": "hooks/commit_memory.py", "content": "import os\n"}
	assert propose("Speed up the hook", [hook]) == (
		"Refused: a proposal only changes files of memory, skills, rules, CLAUDE.md, not hooks/commit_memory.py."
	)
	assert str(propose("Speed up the hook", [hook | {"path": "memory/../hooks/commit_memory.py"}])).startswith("Refused")
	assert len(proposals.proposals()) == 1


def test_a_markdown_file_of_a_proposal_ends_with_exactly_two_newlines_and_other_files_are_written_as_given(memory: Path) -> None:
	find("dream_digest").run({})
	files: list[JsonDict] = [
		{"path": "memory/none.md", "content": "No newline"}, {"path": "memory/three.md", "content": "Three\n\n\n"},
		{"path": "memory/MEMORY.md", "content": INDEX + "- [Tests](tests.md) - how to run them\n"},
		{"path": "skills/video/run.py", "content": "print()\n"},
	]
	propose("Add files", files)

	written = {change["path"]: (proposals.PROPOSALS / change["path"]).read_text(encoding="utf-8") for change in files}
	assert written["memory/none.md"] == "No newline\n\n"
	assert written["memory/three.md"] == "Three\n\n"
	assert written["memory/MEMORY.md"].endswith("how to run them\n\n")
	assert written["skills/video/run.py"] == "print()\n"


def test_a_new_skill_is_left_in_place_uncommitted_until_the_user_decides(memory: Path) -> None:
	find("dream_digest").run({})
	skill: JsonDict = {"path": "skills/video/SKILL.md", "content": "---\nname: video\n---\nUpload with gh image.\n\n"}
	assert propose("Add the video skill", [skill]) == "Proposal 1 recorded."
	in_place = dream_memory.REPO / "skills" / "video" / "SKILL.md"
	assert in_place.read_text(encoding="utf-8") == skill["content"]
	assert "+Upload with gh image." in str(find("dream_review").run({}))

	assert str(find("dream_apply").run({"number": "1"})) == "Proposal 1 is in the memory."
	assert in_place.read_text(encoding="utf-8") == skill["content"]
	assert dream_memory.git(dream_memory.REPO, "status", "--porcelain").stdout == ""

	find("dream_digest").run({})
	propose("Add the audio skill", [skill | {"path": "skills/audio/SKILL.md"}])
	assert (dream_memory.REPO / "skills" / "audio" / "SKILL.md").is_file()
	find("dream_reject").run({"number": "1", "reason": "no"})
	assert not (dream_memory.REPO / "skills" / "audio" / "SKILL.md").exists()
	assert in_place.is_file()


@pytest.mark.parametrize("first_accepted", [True, False])
def test_each_proposal_keeps_the_index_lines_of_the_others_whichever_the_user_accepts(memory: Path, *, first_accepted: bool) -> None:
	find("dream_digest").run({})
	ward = "- [Ward](ward.md) - what 26.3 lacks\n"
	propose("Say how to run the tests", TESTS_MEMORY)
	ward_memory: list[JsonDict] = [
		{"path": "memory/ward.md", "content": "No ward.\n"}, {"path": "memory/MEMORY.md", "content": INDEX + ward},
	]
	propose("Say what 26.3 lacks", ward_memory)

	if first_accepted:
		find("dream_apply").run({"number": "1"})
	else:
		find("dream_reject").run({"number": "1", "reason": "no"})
	assert str(find("dream_apply").run({"number": "2"})) == "Proposal 2 is in the memory."
	tests = "- [Tests](tests.md) - how to run them\n" if first_accepted else ""
	assert (memory / "MEMORY.md").read_text(encoding="utf-8") == INDEX + tests + ward + "\n"


def test_an_accepted_proposal_joins_what_sessions_wrote_meanwhile_and_one_the_memory_outgrew_is_set_aside(memory: Path) -> None:
	find("dream_digest").run({})
	propose("Say how to run the tests", TESTS_MEMORY)
	propose("Move the cache", [{"path": "memory/cache.md", "content": "The cache lives on E:.\n"}])
	junction = "The cache lives on D:, behind a junction.\n"
	write_memory(memory, {"MEMORY.md": INDEX + "- [Ward](ward.md) - what 26.3 lacks\n", "cache.md": junction})

	action, arguments = route("Applique la proposition 1.") or (None, {})
	assert action
	assert action.run(arguments) == "Proposal 1 is in the memory."
	assert (memory / "tests.md").read_text(encoding="utf-8") == "Run the tests with uv.\n\n"
	assert set((memory / "MEMORY.md").read_text(encoding="utf-8").strip().splitlines()) == {
		"- [Cache](cache.md) - where the cache lives", "- [Ward](ward.md) - what 26.3 lacks", "- [Tests](tests.md) - how to run them",
	}

	applied = dream_memory.git(dream_memory.REPO, "rev-parse", "HEAD").stdout
	(memory / "notes.md").write_text("Written by a session, not committed yet.\n", encoding="utf-8", newline="\n")
	assert str(find("dream_apply").run({"number": "2"})).startswith("The memory changed since proposal 2 was made")
	assert dream_memory.git(dream_memory.REPO, "rev-parse", "HEAD").stdout == applied
	assert dream_memory.git(dream_memory.REPO, "status", "--porcelain").stdout == "?? memory/notes.md\n"
	assert (memory / "cache.md").read_text(encoding="utf-8") == junction
	assert find("dream_review").run({}) == "No proposal is waiting."


def test_a_proposal_waits_while_a_session_has_staged_a_memory(memory: Path) -> None:
	find("dream_digest").run({})
	propose("Move the cache", [{"path": "memory/cache.md", "content": "The cache lives on E:.\n"}])
	write_memory(memory, {"cache.md": "The cache lives on D:, behind a junction.\n"})
	(memory / "staged.md").write_text("Staged by a session.\n", encoding="utf-8", newline="\n")
	dream_memory.git(memory, "add", "staged.md")

	assert str(find("dream_apply").run({"number": "1"})).startswith("A session is saving the memory right now")
	assert dream_memory.git(dream_memory.REPO, "status", "--porcelain").stdout == "A  memory/staged.md\n"
	assert "Proposal 1" in str(find("dream_review").run({}))


def test_a_refused_proposal_leaves_the_review_and_its_reason_reaches_the_next_dream(memory: Path) -> None:
	find("dream_digest").run({})
	propose("Say how to run the tests", TESTS_MEMORY)
	review = str(find("dream_review").run({}))
	assert review.startswith("Proposal 1: Say how to run the tests\n\nAsked in 2 sessions")
	assert "+Run the tests with uv." in review
	assert "still wait" in str(find("dream").run({}))
	assert "still wait" in str(find("dream_digest").run({}))

	action, arguments = route("Refuse la proposition 1, parce que c'est déjà dans le README.") or (None, {})
	assert action
	action.run(arguments)

	assert find("dream_review").run({}) == "No proposal is waiting."
	assert "- Say how to run the tests: c'est déjà dans le README" in str(find("dream_digest").run({}))
	assert not proposals.proposals()


@pytest.fixture
def launched(memory: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
	""" The commands that start the sister sessions of the dream, none of which runs. """
	commands: list[tuple[str, ...]] = []

	def run(*command: str, **_: object) -> subprocess.CompletedProcess[str]:
		commands.append(command)
		return subprocess.CompletedProcess(command, 0, "backgrounded - ab12 - Dream", "")

	def ignored(*_: object) -> None:
		return None

	monkeypatch.setattr(children, "WAITING", tmp_path / "children.json")
	monkeypatch.setattr(children, "run", run)
	monkeypatch.setattr(children, "lower_priority", ignored)
	monkeypatch.setattr(children.Children, "start_watching", ignored)
	def account(_: object) -> str:
		return "default"

	for module in (dream, repair):
		monkeypatch.setattr(module, "CHILDREN", children.Children())
		monkeypatch.setattr(module, "ask_core", account)
	return commands


@pytest.mark.parametrize(("asked", "readers"), [
	({}, "model sonnet, effort high"),
	({"readers": "opus", "readers_effort": "max"}, "model opus, effort max"),
])
def test_the_readers_of_a_dream_run_on_sonnet_in_high_unless_the_user_names_a_model_and_an_effort(
	launched: list[tuple[str, ...]], asked: dict[str, str], readers: str,
) -> None:
	find("dream").run(asked)
	assert [command[-1].splitlines()[-1] for command in launched] == [f"Readers: {readers}"]


def test_a_dream_that_leaves_problems_open_starts_a_repair_once(launched: list[tuple[str, ...]]) -> None:
	find("dream_digest").run({})
	assert "(ab12)" in str(find("dream_done").run({"problems": "2"}))
	assert [command[1:3] for command in launched] == [("-n", "Repair")]

	assert str(find("dream_done").run({"problems": "2"})).startswith("Refused")
	find("dream_digest").run({})
	find("dream_done").run({"problems": "0"})
	assert len(launched) == 1


def test_a_dream_without_an_index_still_digests_and_proposes_one_and_without_a_memory_repository_says_so(
	memory: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	dream_memory.git(memory, "rm", "-q", "MEMORY.md")
	dream_memory.git(memory, "commit", "-m", "No index")
	assert "MEMORY.md: none" in str(find("dream_digest").run({}))
	assert propose("Say how to run the tests", TESTS_MEMORY) == "Proposal 1 recorded."

	(tmp_path / "nowhere").mkdir()
	monkeypatch.setattr(dream, "REPO", tmp_path / "nowhere")
	monkeypatch.setattr(proposals, "REPO", tmp_path / "nowhere")
	assert str(find("dream_digest").run({})).startswith("Refused: the shared memory")
	assert "no shared memory" in str(dream.launch()).lower()

