""" Her conversations, the accounts they run on, and the core that routes their events and switches their account. """
# Imports
import json
import os
import time
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication

from clairechan import claude_code
from clairechan.claude_code import transcripts
from clairechan.conversations import accounts as accounts_module
from clairechan.conversations.accounts import Account, Pool
from clairechan.conversations.registry import Conversation, Registry
from clairechan.face.actions.everyday import alarms
from clairechan.paths import ROOT


# Functions
def test_the_conversation_of_an_older_app_is_kept_and_new_ones_are_found_by_number_or_title(tmp_path: Path) -> None:
	session_id = tmp_path / "session_id"
	session_id.write_text("old", encoding="utf-8")
	registry = Registry(tmp_path / "conversations.json", session_id)
	assert registry.current() == Conversation("old", session="old", updated=registry.current().updated)

	tests = registry.add("les tests de l'appli")
	assert registry.current() is tests
	assert not session_id.exists()
	registry.add("la météo")
	assert registry.find("2") is tests
	assert registry.find("Les Tests") is tests
	assert registry.find("les testes de l'appli") is tests
	assert registry.find("cuisine") is None
	assert registry.listing() == "1. la météo (current)\n2. les tests de l'appli\n3. New conversation"

	registry.focus(registry.conversations[2])
	reloaded = Registry(tmp_path / "conversations.json", session_id)
	assert reloaded.current().id == "old"
	assert session_id.read_text(encoding="utf-8") == "old"


def test_the_accounts_are_read_from_their_file_or_default_to_the_one_of_claude_code(tmp_path: Path) -> None:
	assert Pool.load(tmp_path / "none.toml").accounts == [Account("default")]
	file = tmp_path / "accounts.toml"
	file.write_text(
		'[[account]]\nname = "perso"\ntoken_file = "~/perso.token"\n\n[[account]]\nname = "pro"\nconfig = "C:/claude-pro"\n',
		encoding="utf-8",
	)
	assert Pool.load(file).accounts == [Account("perso", token=Path.home() / "perso.token"), Account("pro", Path("C:/claude-pro"))]

	token = tmp_path / "pro.token"
	token.write_text("sk-ant-oat-test\n", encoding="utf-8")
	assert claude_code.environment(Path("C:/claude-pro"), token)[claude_code.TOKEN_VAR] == "sk-ant-oat-test"
	assert claude_code.environment(Path("C:/claude-pro"))[claude_code.CONFIG_VAR] == str(Path("C:/claude-pro"))


def test_an_agent_gets_gits_bash_before_wsl_and_uv_never_syncs_the_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	monkeypatch.setattr(claude_code, "GIT_BIN", Path("C:/Git/bin"))
	monkeypatch.delenv("UV_NO_SYNC", raising=False)

	in_the_app = claude_code.environment(folder=ROOT / "tests")
	assert in_the_app["PATH"].startswith(f"{Path('C:/Git/bin')}{os.pathsep}")
	assert in_the_app["UV_NO_SYNC"] == "1"
	assert "UV_NO_SYNC" not in claude_code.environment(folder=tmp_path)


def test_a_key_a_newer_version_wrote_does_not_set_the_conversations_aside(tmp_path: Path) -> None:
	file = tmp_path / "conversations.json"
	file.write_text(
		'{"focused": "b", "conversations": [{"id": "a", "colour": "blue"}, {"id": "b", "title": "two", "colour": "red"}]}',
		encoding="utf-8",
	)
	registry = Registry(file, tmp_path / "session_id")
	assert [conversation.id for conversation in registry.conversations] == ["a", "b"]
	assert registry.current().title == "two"
	assert not (tmp_path / "conversations.broken").exists()


def test_a_file_of_conversations_written_before_is_loaded_and_written_back_as_it_was(tmp_path: Path) -> None:
	written = (
		'{"focused": "b", "conversations": [{"id": "a", "title": "one", "session": "s1", "account": "perso", "updated": 5.5, '
		'"cwd": "D:/dev", "model": "opus", "effort": "high"}, {"id": "b", "title": "", "session": "", "account": "default", '
		'"updated": 0.0, "cwd": "", "model": "", "effort": ""}]}'
	)
	file = tmp_path / "conversations.json"
	file.write_text(written, encoding="utf-8")
	registry = Registry(file, tmp_path / "session_id")
	assert registry.conversations[0] == Conversation(
		"a", title="one", session="s1", account="perso", updated=5.5, cwd="D:/dev", model="opus", effort="high",
	)
	assert registry.current().id == "b"

	registry.save()
	back = json.loads(file.read_text(encoding="utf-8"))
	assert [each.pop("unanswered") for each in back["conversations"]] == [[], []]
	assert back == json.loads(written)


def test_a_pending_timer_is_kept_as_a_pair_of_its_time_and_what_it_is_for(
	app: QApplication, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(alarms, "PENDING", tmp_path / "alarms.json")
	due = time.time() + 1000
	alarms.Alarms().arm(due, "les pâtes")
	assert json.loads(alarms.PENDING.read_text(encoding="utf-8")) == [[due, "les pâtes"]]


def test_a_broken_file_of_conversations_or_an_account_without_a_name_does_not_stop_the_app(tmp_path: Path) -> None:
	file = tmp_path / "conversations.json"
	file.write_text('{"focused": "a", "conversations": [{"id": 5}]}', encoding="utf-8")
	registry = Registry(file, tmp_path / "session_id")
	assert len(registry.conversations) == 1
	assert registry.current().id != "5"
	assert (tmp_path / "conversations.broken").exists()

	accounts = tmp_path / "accounts.toml"
	accounts.write_text('[[account]]\nconfig = "C:/claude-pro"\n\n[[account]]\nname = "perso"\n', encoding="utf-8")
	assert Pool.load(accounts).accounts == [Account("perso")]
	accounts.write_text("[[account]\n", encoding="utf-8")
	assert Pool.load(accounts).accounts == [Account("default")]


def test_an_account_key_of_the_wrong_type_is_logged_with_its_path_and_leaves_the_default_account(
	tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
	accounts = tmp_path / "accounts.toml"
	accounts.write_text('[[account]]\nname = "perso"\n\n[[account]]\nname = "pro"\nengine = 3\n', encoding="utf-8")
	assert Pool.load(accounts).accounts == [Account("default")]
	assert "$.account[1].engine" in caplog.text


def test_a_new_claude_account_runs_with_the_users_rules_memory_instructions_and_settings(
	tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	home = tmp_path / ".claude"
	(home / "rules").mkdir(parents=True)
	(home / "rules" / "python.md").write_text("Tabs.", encoding="utf-8")
	(home / "settings.json").write_text('{"effortLevel": "high"}', encoding="utf-8")
	monkeypatch.setattr(accounts_module, "CONFIG", home)
	own_skills = tmp_path / ".claude-pro" / "skills"
	own_skills.mkdir(parents=True)
	pool = Pool([Account("default"), Account("pro", tmp_path / ".claude-pro"), Account("codex", tmp_path / ".codex", engine="codex")])

	pool.share_config()
	pro = tmp_path / ".claude-pro"
	assert (pro / "rules" / "python.md").read_text(encoding="utf-8") == "Tabs."
	assert (pro / "CLAUDE.md").read_text(encoding="utf-8") == f"@{(home / 'CLAUDE.md').as_posix()}\n"
	assert own_skills.is_dir() and not (pro / "memory").exists()
	assert not (tmp_path / ".codex").exists()

	(home / "settings.json").write_text('{"effortLevel": "low"}', encoding="utf-8")
	pool.share_config()
	assert json.loads((pro / "settings.json").read_text(encoding="utf-8")) == {"effortLevel": "low"}


def test_an_account_whose_config_or_token_file_is_empty_has_no_path(tmp_path: Path) -> None:
	accounts = tmp_path / "accounts.toml"
	accounts.write_text('[[account]]\nname = "perso"\nconfig = ""\ntoken_file = ""\n', encoding="utf-8")
	assert Pool.load(accounts).accounts == [Account("perso")]


def age(file: Path, seconds: float) -> None:
	""" Dates the file's last change `seconds` back from now. """
	when = time.time() - seconds
	os.utime(file, (when, when))


def test_a_transcript_is_carried_to_another_account_unless_it_holds_a_newer_one(tmp_path: Path) -> None:
	source, target = tmp_path / "a" / "projects", tmp_path / "b" / "projects"
	(source / "D--home" / "abc" / "subagents").mkdir(parents=True)
	(source / "D--home" / "abc.jsonl").write_text("first", encoding="utf-8")
	(source / "D--home" / "abc" / "subagents" / "agent-1.jsonl").write_text("agent", encoding="utf-8")
	age(source / "D--home" / "abc.jsonl", 60)
	transcripts.carry("abc", source, target)
	assert (target / "D--home" / "abc.jsonl").read_text(encoding="utf-8") == "first"
	assert (target / "D--home" / "abc" / "subagents" / "agent-1.jsonl").exists()

	(target / "D--home" / "abc.jsonl").write_text("newer", encoding="utf-8")
	transcripts.carry("abc", source, target)
	transcripts.carry("other", source, target)
	assert (target / "D--home" / "abc.jsonl").read_text(encoding="utf-8") == "newer"
	assert not (target / "D--home" / "other.jsonl").exists()


def test_a_conversation_back_on_its_first_account_resumes_what_it_wrote_on_the_second(tmp_path: Path) -> None:
	first, second = tmp_path / "a" / "projects", tmp_path / "b" / "projects"
	(first / "D--home").mkdir(parents=True)
	(first / "D--home" / "abc.jsonl").write_text("on A\n", encoding="utf-8")
	age(first / "D--home" / "abc.jsonl", 120)
	transcripts.carry("abc", first, second)
	with (second / "D--home" / "abc.jsonl").open("a", encoding="utf-8") as transcript:
		transcript.write("on B\n")
	age(second / "D--home" / "abc.jsonl", 60)

	# Its session entered a worktree there, whose project folder Claude Code moved the transcript to
	(second / "D--home").rename(second / "D--home-worktree")
	transcripts.carry("abc", second, first)
	assert [path.read_text(encoding="utf-8") for path in transcripts.sessions("abc", first)] == ["on A\non B\n"]

