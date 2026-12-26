""" The formats of Claude Code the app reads, and the probes that name the ones a new version changed. """
# Imports
import base64
import json
import logging
import subprocess
import tracemalloc
import urllib.request
from pathlib import Path

import pytest
from claude_hooks import body, payload
from fastapi.testclient import TestClient
from hub_clients import receive_until
from PySide6.QtWidgets import QApplication
from stouputils.typing import JsonDict
from waiting import eventually

from clairechan.app.sessions.hook_server import HookServer
from clairechan.app.sessions.stream import StreamSession
from clairechan.claude_code import (
	COMPACTED,
	NOTES_OPEN,
	background,
	catalog,
	hooks,
	panels,
	probes,
	resume,
	stream,
	terminal,
	transcripts,
	trust,
	updates,
)
from clairechan.claude_code.progress import Progress, Prompt, Reply
from clairechan.claude_code.thinking import Thought
from clairechan.hub.store import Store

# Constants
LIMITS: str = json.dumps({"type": "control_response", "response": {"response": {"rate_limits": {
	"five_hour": {"utilization": 22, "resets_at": "2026-10-14T01:30:00+00:00"}, "seven_day": {"utilization": 27, "resets_at": None},
}}}})
CONTEXT_PANEL: str = (
	"**Model:** claude-sonnet-5-5  \n**Tokens:** 1k / 1m (0%)\n\n### Estimated usage by category\n\n| Messages | 1k | 0.1% |\n"
)
HELP: str = " ".join((*stream.FLAGS, *terminal.FLAGS, *background.FLAGS, background.ATTACH_HELP, background.RESPAWN_HELP))


# Functions
def test_a_conversation_resumes_the_session_named_if_found_else_its_own_else_starts_one_under_its_id_or_a_new_one(
	tmp_path: Path,
) -> None:
	projects = tmp_path / "projects"

	def wrote(session: str) -> None:
		(projects / "home").mkdir(parents=True, exist_ok=True)
		(projects / "home" / f"{session}.jsonl").write_text("{}", encoding="utf-8")

	assert resume.pick("", "c1", projects) == ["--session-id", "c1"]
	assert resume.pick("s1", "c1", projects) == ["--session-id", "c1"]
	wrote("s1")
	assert resume.pick("s1", "c1", projects) == ["--resume", "s1"]
	wrote("c1")
	assert resume.pick("", "c1", projects) == ["--resume", "c1"]
	elsewhere = resume.pick("s2", "c1", projects)
	assert elsewhere[0] == "--session-id"
	assert elsewhere[1] not in {"c1", "s2"}


def test_context_size_is_read_from_the_last_reply_until_a_compaction(tmp_path: Path) -> None:
	usage = {"input_tokens": 2, "cache_read_input_tokens": 120_000, "cache_creation_input_tokens": 3000}
	reply = {"type": "assistant", "message": {"role": "assistant", "usage": usage}}
	transcript = tmp_path / "session.jsonl"
	transcript.write_text("\n".join(json.dumps(entry) for entry in [reply, {"type": "last-prompt"}]), encoding="utf-8")
	assert transcripts.context_tokens(transcript) == 123_002

	boundary = {"type": "system", "subtype": "compact_boundary"}
	transcript.write_text("\n".join(json.dumps(entry) for entry in [reply, boundary, {"type": "user"}]), encoding="utf-8")
	assert transcripts.context_tokens(transcript) == 0


def test_a_transcript_reads_the_same_from_its_end_whatever_the_pieces_cut_and_stops_at_the_last_prompt(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	rows: list[JsonDict] = [
		{"type": "user", "message": {"content": "Avant"}},
		{"type": "user", "message": {"content": "Et la météo ?"}},
		{"type": "user", "message": {"content": [{"type": "tool_result", "content": "é" * 40}]}},
		{"type": "assistant", "message": {"content": [{"type": "text", "text": "Il pleut à Orléans."}]}},
	]
	written = "\n".join(json.dumps(row, ensure_ascii=False) for row in rows).encode()
	transcript = tmp_path / "session.jsonl"
	# The last line is still being written, and stops within a character
	transcript.write_bytes(written + b'\n\n{"type":"assistant","message":"\xc3')

	assert list(transcripts.read_rows(transcript)) == rows
	for piece in range(1, 60):
		monkeypatch.setattr(transcripts, "TAIL_BYTES", piece)
		assert list(transcripts.rows_from_end(transcript)) == rows[::-1]
		assert list(transcripts.last_turn(transcript)) == rows[:0:-1]


def test_a_transcript_that_moves_to_another_project_is_followed_from_the_line_it_was_read_to(tmp_path: Path) -> None:
	first, moved = tmp_path / "site" / "s1.jsonl", tmp_path / "site-worktree" / "s1.jsonl"
	for folder in (first.parent, moved.parent):
		folder.mkdir()
	first.write_bytes(b'{"text":"un"}\n{"text":"deux"}\n')
	tail = transcripts.Tail(first, "s1")
	assert tail.read() == [{"text": "un"}, {"text": "deux"}]

	first.unlink()
	# The entries kept at its start may be written again, longer
	moved.write_bytes('{"text":"un","cwd":"é"}\n{"text":"deux"}\n{"text":"trois"}\n'.encode())
	assert tail.read() == [{"text": "trois"}]
	assert tail.read() == []


def test_the_last_turn_of_a_long_transcript_is_read_without_what_comes_before_it(tmp_path: Path) -> None:
	usage = {"input_tokens": 1, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}
	picture = json.dumps({"type": "user", "message": {"content": [{"type": "tool_result", "content": "A" * 1_000_000}]}}) + "\n"
	turn = [{"type": "user", "message": {"content": "Salut"}}, {"type": "assistant", "message": {"id": "m1", "usage": usage}}]
	transcript = tmp_path / "session.jsonl"
	with transcript.open("w", encoding="utf-8", newline="\n") as file:
		file.writelines(picture for _ in range(30))
		file.writelines(json.dumps(row) + "\n" for row in turn)

	tracemalloc.start()
	try:
		assert list(transcripts.last_turn(transcript)) == turn[::-1]
		assert transcripts.context_tokens(transcript) == 1
		assert len(transcripts.exchanges(transcripts.read_rows(transcript))) == 1
		assert tracemalloc.get_traced_memory()[1] < 10_000_000
	finally:
		tracemalloc.stop()


def test_the_notes_the_app_adds_to_a_prompt_for_the_model_stay_out_of_its_text() -> None:
	row = {"message": {"content": "Salut" + NOTES_OPEN + "La session Reve a fini.)"}}
	assert transcripts.texts_of(row) == ["Salut"]


def test_a_prompt_wrapped_in_a_paste_block_by_claude_code_is_a_prompt_of_the_text_it_holds() -> None:
	row = {"type": "user", "message": {"content": '\n\n<pasted_content id="7fdb">\nLance les tests.\n</pasted_content id="7fdb">\n'}}
	assert transcripts.is_prompt(row) and transcripts.texts_of(row) == ["Lance les tests."]


def test_a_compaction_asked_for_is_a_turn_of_its_own_and_its_summary_is_no_prompt() -> None:
	def user(text: str, **fields: bool) -> JsonDict:
		return {"type": "user", "message": {"content": text}, **fields}

	name = "<command-name>/compact</command-name>\n<command-message>compact</command-message>"
	progress = Progress()
	rows = [
		user("This session is being continued from a previous conversation.", isCompactSummary=True),
		user("<local-command-caveat>Caveat</local-command-caveat>", isMeta=True),
		user(f"{name}\n<command-args></command-args>"),
		user("<local-command-stdout>Compacted</local-command-stdout>"),
	]
	assert progress.steps(rows) == [Prompt("/compact")]
	assert progress.end() == [Reply(COMPACTED)]
	assert progress.steps([user(f"{name}\n<command-args>keep the plan</command-args>")]) == [Prompt("/compact keep the plan")]


@pytest.mark.parametrize("display", ["updates", "summarized"])
def test_a_note_to_the_user_is_a_text_of_a_sister_session_and_its_reasoning_is_told_apart_when_it_is_shown(display: str) -> None:
	def entry(kind: str, text: str) -> JsonDict:
		signature = base64.b64encode(b"\x12\x11\x08$8\x01B" + bytes([len(kind)]) + kind.encode() + b"\x12\x0c").decode()
		block = {"type": "thinking", "thinking": text, "signature": signature}
		return {"type": "assistant", "thinkingDisplay": display, "message": {"content": [block]}}

	shown = display == "summarized"
	rows = [entry("narration", "Je lance les tests.\n\n"), entry("thinking", "I should run them." if shown else "")]
	progress = Progress()
	assert progress.steps(rows) == [stream.Said("Je lance les tests."), *([Thought("I should run them.")] if shown else [])]
	assert progress.end() == [Reply("Je lance les tests.")]


def test_a_note_to_the_user_is_a_text_of_a_headless_session_and_its_reasoning_is_told_apart_when_it_is_shown() -> None:
	content: list[JsonDict] = [
		{"type": "thinking", "thinking": ""}, {"type": "thinking", "thinking": "Je lance les tests."},
		{"type": "thinking", "thinking": "I should run them."},
		{"type": "tool_use", "name": "Bash", "input": {}},
	]
	line = {"type": "assistant", "message": {"content": content}, "narration_block_indexes": [1]}
	assert stream.read(json.dumps(line)) == [
		stream.Said("Je lance les tests."), Thought("I should run them."), stream.Used("Bash", {}),
	]


def test_a_headless_turn_that_ends_without_a_word_has_an_empty_reply_and_a_failed_one_says_why() -> None:
	line = {"type": "result", "subtype": "success", "is_error": False, "result": ""}
	assert stream.read(json.dumps(line)) == [stream.Finished(failed=False, text="")]
	failed = {"type": "result", "subtype": "error_during_execution", "is_error": True}
	assert stream.read(json.dumps(failed)) == [stream.Finished(failed=True, text="error_during_execution")]


def test_the_selection_the_editor_adds_before_a_prompt_is_left_out_of_it() -> None:
	row = {"type": "user", "message": {"content": [
		{"type": "text", "text": "<ide_selection>The user selected the lines 76 to 76 from cables.py.</ide_selection>"},
		{"type": "text", "text": "Lance les tests."},
	]}}
	assert transcripts.is_prompt(row) and transcripts.texts_of(row) == ["Lance les tests."]


@pytest.fixture
def claude_code(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
	""" A Claude Code whose surfaces all have the shape the app expects, and the version it reports as the only item of the list. """
	version = ["2.1.322"]
	def run(*arguments: str, **_options: object) -> subprocess.CompletedProcess[str]:
		return subprocess.CompletedProcess(arguments, 0, stdout=version[0] if arguments == ("--version",) else HELP)
	def answer(*arguments: str, given: str = "", **_options: object) -> subprocess.CompletedProcess[str]:
		if given == panels.ASK_LIMITS:
			return subprocess.CompletedProcess(arguments, 0, LIMITS)
		# `claude` resumes only a session of the account it runs on
		resumed = list((tmp_path / "projects").glob(f"*/{arguments[arguments.index('--resume') + 1]}.jsonl"))
		return subprocess.CompletedProcess(arguments, 0, CONTEXT_PANEL if resumed else "No conversation found")
	def rows(_creationflags: int) -> list[JsonDict]:
		return [{"kind": "background", "state": "blocked", "id": "c63df584", "sessionId": "abc"}]

	job = tmp_path / "jobs" / "c63df584" / "state.json"
	job.parent.mkdir(parents=True)
	job.write_text(json.dumps(dict.fromkeys(background.JOB_KEYS, "")), encoding="utf-8")
	monkeypatch.setenv("CLAUDE_CONFIG_DIR", str(tmp_path))

	reply = {"type": "assistant", "message": {"id": "m1", "usage": dict.fromkeys(transcripts.CONTEXT_KINDS, 1)}}
	project = tmp_path / "projects" / "D--repo"
	project.mkdir(parents=True)
	(project / "abc.jsonl").write_text(json.dumps(reply), encoding="utf-8")
	(tmp_path / "claude.json").write_text(json.dumps({"projects": {"d:/repo": {trust.KEY: True}}}), encoding="utf-8")
	def measure_copy(session: str) -> str:
		measured: JsonDict = {"categories": [], "totalTokens": 1, "maxTokens": 9}
		copied = list((tmp_path / "projects").glob(f"*/{session}.jsonl"))
		return json.dumps({"type": "control_response", "response": {"subtype": "success", "response": measured}}) if copied else ""
	monkeypatch.setattr(probes, "run", run)
	monkeypatch.setattr(probes, "measure_copy", measure_copy)
	monkeypatch.setattr(panels, "run", answer)
	monkeypatch.setattr(background, "rows", rows)
	monkeypatch.setattr(probes, "PROJECTS", tmp_path / "projects")
	monkeypatch.setattr(probes, "VERSION_FILE", tmp_path / "claude_version")
	monkeypatch.setattr(trust, "FILE", tmp_path / "claude.json")
	monkeypatch.setattr(hooks, "SEEN", tmp_path / "hook_payloads.json")
	monkeypatch.setattr(stream, "SEEN", tmp_path / "stream_lines.json")
	return version


def test_probes_stay_quiet_on_a_version_whose_formats_have_not_changed(claude_code: list[str]) -> None:
	update = probes.after_update()
	assert update == probes.Update("2.1.322", {})
	assert probes.after_update() is None

	claude_code[0] = "2.1.323"
	assert probes.after_update() == probes.Update("2.1.323", {})


def test_new_models_are_told_even_when_claude_code_does_not_update(monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(updates, "COMMAND", ("no-such-claude",))
	told: list[dict[str, str]] = []

	def tell() -> None:
		told.append(catalog.versions())
		raise SystemExit

	with pytest.raises(SystemExit):
		updates.follow(tell)
	assert told == [{"opus": "5.5", "sonnet": "5.5", "fable": "5.2", "haiku": "5.5"}]


def test_a_version_that_changes_a_format_is_announced_with_the_surface_it_broke(
	claude_code: list[str], monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
	probes.after_update()
	claude_code[0] = "2.1.400"
	def requests_refused(*arguments: str, **_options: object) -> subprocess.CompletedProcess[str]:
		return subprocess.CompletedProcess(arguments, 0, '{"type": "control_response", "response": {"subtype": "error"}}')
	def rows_without_state(_creationflags: int) -> list[JsonDict]:
		return [{"kind": "background", "status": "idle", "id": "c63df584", "sessionId": "abc"}]
	monkeypatch.setattr(panels, "run", requests_refused)
	monkeypatch.setattr(background, "rows", rows_without_state)
	(tmp_path / "projects" / "D--repo" / "abc.jsonl").write_text(
		json.dumps({"type": "assistant", "message": {"id": "m1", "usage": {"input_tokens": 1}}}), encoding="utf-8",
	)
	hooks.record(body("PreCompact", session_id="a", transcript_path="b", reason="auto"))
	stream.record(json.dumps({"type": "result", "is_error": False, "result": "Done."}))
	(tmp_path / "tasks" / "abc").mkdir(parents=True)
	(tmp_path / "tasks" / "abc" / "1.json").write_text(json.dumps({"id": "1", "status": "pending"}), encoding="utf-8")

	def copy_not_found(_session: str) -> str:
		return "No conversation found"
	monkeypatch.setattr(probes, "measure_copy", copy_not_found)

	update = probes.after_update()
	assert update
	assert update.version == "2.1.400"
	assert update.broken == {
		"usage": "get_usage does not tell the two limits",
		"context": "the /context panel does not show the model, the size and the table",
		"background": "a background row has no state",
		"transcripts": "usage has no cache_read_input_tokens",
		"hooks": "PreCompact has no trigger",
		"stream": "a result line has no session_id",
		"resume_elsewhere": "a transcript copied into another project does not resume by its id",
		"task_list": "a task has no subject",
	}
	assert sorted(path.name for path in (tmp_path / "projects").iterdir()) == ["D--repo"]


def test_a_transcript_that_no_longer_marks_the_notes_to_the_user_is_announced() -> None:
	usage = dict.fromkeys(transcripts.CONTEXT_KINDS, 1)
	content = [{"type": "thinking", "thinking": "Je lance les tests."}]
	row: JsonDict = {"type": "assistant", "message": {"id": "m1", "content": content, "usage": usage}}
	assert transcripts.broken_rows([row | {"thinkingDisplay": "updates"}]) is None
	assert transcripts.broken_rows([row]) == "a thinking block does not say how it is displayed"


def test_a_sessions_copy_is_put_where_resume_finds_it_once_over_any_other_of_its_transcripts(tmp_path: Path) -> None:
	copy = tmp_path / "copy"
	(copy / "s1" / "subagents").mkdir(parents=True)
	(copy / "s1.jsonl").write_text('{"type":"user"}\n', encoding="utf-8")
	(copy / "s1" / "subagents" / "agent-a.jsonl").write_text("{}\n", encoding="utf-8")
	projects = tmp_path / "projects"

	placed = transcripts.place("s1", copy, projects, Path("/home/me/site"))
	assert placed == projects / "-home-me-site" / "s1.jsonl"
	assert [name for name, _path in transcripts.session_files(placed)] == ["s1.jsonl", "s1/subagents/agent-a.jsonl"]

	# Back on a machine that kept the session twice, as two make `--resume` find none
	(projects / "D--old").mkdir()
	(projects / "D--old" / "s1.jsonl").write_text("old\n", encoding="utf-8")
	again = transcripts.place("s1", copy, projects, Path("/elsewhere"))
	assert transcripts.sessions("s1", projects) == [again]
	assert again.read_text(encoding="utf-8") == '{"type":"user"}\n'


def never_ask(_tool: str, _tool_input: JsonDict) -> str | None:
	return None


def test_the_hook_server_logs_a_payload_it_does_not_follow_and_answers_nothing_so_the_next_is_still_followed(
	app: QApplication, caplog: pytest.LogCaptureFixture,
) -> None:
	server = HookServer(never_ask, StreamSession)
	followed: list[hooks.Event] = []

	def follow(_conversation: str, event: hooks.Event) -> None:
		followed.append(event)

	server.posted.connect(follow)

	def post(payload: bytes) -> bytes:
		with urllib.request.urlopen(urllib.request.Request(f"{server.url}/c1", payload)) as response:
			return response.read()

	with caplog.at_level(logging.WARNING, logger="clairechan"):
		assert post(body("Notification", message="Needs you")) == b""
		assert post(body("PreCompact")) == b""
		assert post(b"not json") == b""
	assert [record.getMessage().split()[2] for record in caplog.records] == ["Notification", "PreCompact", "?"]

	assert post(body("PreCompact", trigger="manual")) == b""
	eventually(lambda: followed, "the next payload to be followed")
	assert followed == [hooks.PreCompact(session_id="s1", transcript_path="", trigger="manual")]


def test_the_hubs_terminal_hooks_log_a_payload_they_do_not_follow_and_answer_nothing_so_the_next_is_still_followed(
	store: Store, client: TestClient, caplog: pytest.LogCaptureFixture,
) -> None:
	terminal, phone = store.pair("pc-terminal", "terminal"), store.pair("phone", "client")
	headers = {"Authorization": f"Bearer {terminal}"}
	with client.websocket_connect(f"/ws/client?token={phone}") as user, caplog.at_level(logging.WARNING, logger="clairechan.hub"):
		assert client.post("/api/hook", json=payload("Notification", message="Needs you"), headers=headers).status_code == 204
		assert client.post("/api/hook", json=payload("UserPromptSubmit"), headers=headers).status_code == 204
		assert client.post("/api/hook", content=b"[1]", headers=headers).status_code == 400
		assert [record.getMessage().split()[2] for record in caplog.records] == ["Notification", "UserPromptSubmit"]

		assert client.post("/api/hook", json=payload("UserPromptSubmit", prompt="Range tout."), headers=headers).status_code == 204
		assert receive_until(user, "event", "prompt")["text"] == "Range tout."


def test_an_account_of_its_own_folder_skips_the_first_launch_and_trusts_what_the_user_trusts(
	monkeypatch: pytest.MonkeyPatch, tmp_path: Path,
) -> None:
	monkeypatch.setattr(trust, "FILE", tmp_path / "claude.json")
	trust.FILE.write_text(json.dumps({"projects": {"d:/repo": {trust.KEY: True}, "d:/other": {}}}), encoding="utf-8")
	account = tmp_path / "account"
	account.mkdir()
	(account / ".claude.json").write_text('{"userID": "u"}', encoding="utf-8")

	trust.prepare(account, tmp_path / "work")

	own = trust.read(account / ".claude.json")
	assert own["userID"] == "u" and own["hasCompletedOnboarding"]
	assert set(own["projects"]) == {"d:/repo", (tmp_path / "work").as_posix()}


def test_a_folder_vs_code_trusted_under_a_lowercase_drive_is_trusted_under_the_name_claude_bg_looks_up() -> None:
	trust.FILE.write_text(json.dumps({"projects": {"d:/repo": {trust.KEY: True}}}), encoding="utf-8")
	assert not trust.is_trusted(Path("D:/repo"))

	trust.trust(Path("D:/repo"))
	assert trust.is_trusted(Path("D:/repo"))
	assert trust.read()["projects"] == {"d:/repo": {trust.KEY: True}, "D:/repo": {trust.KEY: True}}

