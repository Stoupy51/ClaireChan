""" The dream's tools, on a git repository made like the one of the shared memory. """
# Imports
import json
import os
import shutil
import time
from pathlib import Path

import pytest
from stouputils.typing import JsonDict

from clairechan.face.actions import find, route
from clairechan.face.actions.dream import memory as dream_memory, proposals, rollouts, service as dream, transcripts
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
		"SESSIONS": tmp_path / "codex" / "sessions",
	}
	for module in (dream_memory, dream, proposals, transcripts, rollouts):
		for name, folder in folders.items():
			if hasattr(module, name):
				monkeypatch.setattr(module, name, folder)
	shutil.copytree(committed, dream_memory.REPO)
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
	find("dream_done").run({})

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
	find("dream_done").run({})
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
	find("dream_done").run({})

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


def test_a_dream_that_stops_before_it_is_done_leaves_its_transcripts_for_the_next_one(memory: Path) -> None:
	session = dream.PROJECTS / "project" / "abc.jsonl"
	session.parent.mkdir(parents=True)
	said = {"type": "user", "message": {"content": "Hier"}, "cwd": "D:/repo", "timestamp": "2026-11-12T10:00:00Z"}
	session.write_text(json.dumps(said) + "\n", encoding="utf-8", newline="\n")

	find("dream_digest").run({})
	assert "Digest file" in str(find("dream_digest").run({}))
	assert str(find("dream_done").run({})).startswith("Done")
	assert "No digest file" in str(find("dream_digest").run({}))
	assert str(find("dream_done").run({})).startswith("Done")
	assert str(find("dream_done").run({})).startswith("Refused")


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

