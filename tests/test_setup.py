""" The setup switches between the Windows app, the hub and both, again and again, without losing the hub's settings or tokens,
and guides the user through her accounts. """
# Imports
import sys
import tomllib
from collections.abc import Iterator
from dataclasses import replace
from pathlib import Path

import pytest

from clairechan import config, setup
from clairechan.agents import accounts
from clairechan.agents.accounts import Pool
from clairechan.hub import cli
from clairechan.hub.settings import HubSettings


# Fixtures
@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" Her data folder, with the voice and Claude Code steps left out: they download gigabytes and open Claude Code. """
	files = {"SETTINGS": "hub.toml", "PAUSED": "hub.off.toml", "RUNNER_TOKEN": "runner.token", "TERMINAL_TOKEN": "terminal.token"}
	for name, file in files.items():
		monkeypatch.setattr(setup, name, tmp_path / file)
	monkeypatch.setattr(setup, "APP_DATA", tmp_path)
	monkeypatch.setattr(config, "USER_CONFIG", tmp_path / "config.toml")
	monkeypatch.setattr(accounts, "FILE", tmp_path / "accounts.toml")
	monkeypatch.setattr(cli, "DATABASE", tmp_path / "hub.db")
	monkeypatch.setattr(setup, "prepare_voice", lambda: None)
	monkeypatch.setattr(setup, "prepare_claude", lambda: None)
	return tmp_path


def run(monkeypatch: pytest.MonkeyPatch, *arguments: str) -> None:
	monkeypatch.setattr(sys, "argv", ["clairechan-setup", *arguments])
	setup.main()


def answer(monkeypatch: pytest.MonkeyPatch, *answers: str) -> None:
	""" Answers the setup's questions in order, as the user would type them. """
	typed: Iterator[str] = iter(answers)

	def typing(_question: str) -> str:
		return next(typed)

	monkeypatch.setattr("builtins.input", typing)


def found(program: str) -> str:
	""" Where `shutil.which` finds a program, every one being installed. """
	return program


# Tests
def test_hub_served_here_then_the_app_alone_then_both_again(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	run(monkeypatch, "--mode", "both", "--url", "https://hub.test:8443", "--listen", "10.8.0.1")
	served = HubSettings.load(data / "hub.toml")
	tokens = [(data / name).read_text(encoding="utf-8") for name in ("runner.token", "terminal.token")]
	assert (served.listen, served.networks, served.port) == (("10.8.0.1",), ("10.8.0.0/24",), 8443)

	run(monkeypatch, "--mode", "app")
	assert not (data / "hub.toml").exists()
	assert setup.current_mode() == "app"

	run(monkeypatch, "--mode", "both")
	assert HubSettings.load(data / "hub.toml") == served
	assert [(data / name).read_text(encoding="utf-8") for name in ("runner.token", "terminal.token")] == tokens


def test_a_hub_served_here_goes_on_under_a_new_port_and_stops_for_another_host(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	run(monkeypatch, "--mode", "both", "--url", "https://hub.test:8443", "--listen", "10.8.0.1", "--network", "10.7.0.0/24")
	served = HubSettings.load(data / "hub.toml")
	run(monkeypatch, "--mode", "both", "--url", "https://hub.test:9443")
	assert HubSettings.load(data / "hub.toml") == replace(served, url="https://hub.test:9443")
	run(monkeypatch, "--mode", "both", "--url", "https://elsewhere.test:8443")
	assert HubSettings.load(data / "hub.toml") == HubSettings("https://elsewhere.test:8443")


def test_a_hub_mode_without_a_terminal_needs_a_url_once(
	data: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
	for mode in ("both", "hub"):
		with pytest.raises(SystemExit) as stopped:
			run(monkeypatch, "--mode", mode)
		assert stopped.value.code == 2
		assert "--url is required" in capsys.readouterr().err
	assert not (data / "hub.toml").exists()


def test_a_token_is_paired_again_for_another_device_and_dropped_for_another_hub(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	runner, terminal = data / "runner.token", data / "terminal.token"
	served = ("--url", "https://hub.test:8443", "--listen", "10.8.0.1")
	run(monkeypatch, "--mode", "both", *served)
	paired = runner.read_text(encoding="utf-8"), terminal.read_text(encoding="utf-8")
	run(monkeypatch, "--mode", "hub", *served)
	assert runner.read_text(encoding="utf-8") != paired[0]
	assert setup.issued_for(runner) == ("https://hub.test:8443", "server")
	run(monkeypatch, "--mode", "both", *served)
	assert setup.issued_for(runner) == ("https://hub.test:8443", "pc")
	assert terminal.read_text(encoding="utf-8") == paired[1]

	run(monkeypatch, "--mode", "both", "--url", "https://elsewhere.test:8443")
	assert not runner.exists()
	runner.write_text("by hand", encoding="utf-8")
	run(monkeypatch, "--mode", "both")
	assert setup.issued_for(runner) == ("https://elsewhere.test:8443", "pc")

	def pasting(_prompt: str) -> str:
		return " pasted "

	monkeypatch.setattr(setup.getpass, "getpass", pasting)
	setup.take_token("https://third.test:8443", asking=True)
	assert (runner.read_text(encoding="utf-8"), setup.issued_for(runner)) == ("pasted", ("https://third.test:8443", "pc"))


def test_hub_on_another_machine_writes_its_url_and_keeps_the_wsl_runner(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	run(monkeypatch, "--mode", "both", "--url", "https://hub.test:8443/", "--wsl")
	assert HubSettings.load(data / "hub.toml") == HubSettings("https://hub.test:8443", wsl=True)
	assert not (data / "runner.token").exists()
	run(monkeypatch, "--mode", "both")
	assert HubSettings.load(data / "hub.toml").wsl


def test_remote_control_is_offered_with_or_without_a_hub(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	(data / "config.toml").write_text(config.DEFAULTS.read_text(encoding="utf-8"), encoding="utf-8")
	assert config.Config.load().remote_control

	run(monkeypatch, "--mode", "app", "--no-remote-control")
	assert not config.Config.load().remote_control
	run(monkeypatch, "--mode", "app", "--remote-control")
	assert config.Config.load().remote_control
	run(monkeypatch, "--mode", "both", "--url", "https://hub.test:8443", "--no-remote-control")
	assert not config.Config.load().remote_control


def test_the_config_goes_where_its_variable_says(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	elsewhere = data / "repository" / "claire" / "config.toml"
	monkeypatch.setenv("CLAIRECHAN_CONFIG", str(elsewhere))
	monkeypatch.setattr(config, "USER_CONFIG", config.user_config())
	run(monkeypatch, "--mode", "app", "--no-remote-control")
	assert "remote_control = false" in elsewhere.read_text(encoding="utf-8")
	assert not (data / "config.toml").exists()


def test_claude_desktop_is_let_in_then_out_again_keeping_the_other_applications(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	run(monkeypatch, "--mode", "app", "--claude-desktop")
	assert config.Config.load().apps["claude.exe"] == "act"
	run(monkeypatch, "--mode", "app", "--no-claude-desktop")
	apps = config.Config.load().apps
	assert "claude.exe" not in apps
	assert apps["firefox.exe"] == "read"


def test_claude_desktop_only_read_stays_read_when_not_asked(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	(data / "config.toml").write_text(config.DEFAULTS.read_text(encoding="utf-8"), encoding="utf-8")
	config.save_setting("apps", '{ "claude.exe" = "read" }', data / "config.toml")
	run(monkeypatch, "--mode", "app")
	assert config.Config.load().apps["claude.exe"] == "read"


def test_her_voice_and_the_wake_phrase_are_switched_by_flag(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	run(monkeypatch, "--mode", "app", "--no-voice", "--no-wake-phrase")
	settings = config.Config.load()
	assert (settings.voice, settings.wake_phrase) == (False, False)
	run(monkeypatch, "--mode", "app", "--voice")
	settings = config.Config.load()
	assert (settings.voice, settings.wake_phrase) == (True, False)


def test_the_branch_to_follow_is_asked_off_by_default_and_set_by_flag(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	(data / "config.toml").write_text(config.DEFAULTS.read_text(encoding="utf-8"), encoding="utf-8")
	assert config.Config.load().update_branch == ""

	run(monkeypatch, "--mode", "app", "--update-branch", "main")
	assert config.Config.load().update_branch == "main"
	run(monkeypatch, "--mode", "app")
	assert config.Config.load().update_branch == "main"
	run(monkeypatch, "--mode", "app", "--update-branch", "")
	assert config.Config.load().update_branch == ""


def test_a_hub_alone_keeps_its_branch_and_voice_and_pairs_a_runner_only_when_it_runs_conversations(
	data: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	served = ("--mode", "hub", "--url", "https://hub.test:8443", "--listen", "10.8.0.1")
	run(monkeypatch, *served, "--no-runner", "--update-branch", "main", "--phone-voice")
	assert not (data / "runner.token").exists()
	run(monkeypatch, *served)
	settings = HubSettings.load(data / "hub.toml")
	assert (settings.update_branch, settings.voice) == ("main", True)
	assert not (data / "runner.token").exists()
	run(monkeypatch, *served, "--runner")
	assert (data / "runner.token").exists()
	assert not (data / "terminal.token").exists()
	run(monkeypatch, *served)
	assert (data / "runner.token").exists()
	run(monkeypatch, *served, "--no-runner")
	assert not (data / "runner.token").exists()


def test_the_guide_adds_a_claude_account_signed_in_from_its_own_folder(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	logins: list[str] = []

	def login(_command: list[str], env: dict[str, str], *, check: bool) -> None:
		logins.append(env["CLAUDE_CONFIG_DIR"])

	monkeypatch.setattr(setup.shutil, "which", found)
	monkeypatch.setattr(setup.subprocess, "run", login)
	monkeypatch.setattr(setup.sys, "platform", "win32")
	folder = data / "claude-pro"
	answer(monkeypatch, "claude", "pro", str(folder), "no")

	setup.guide_accounts(asking=True)
	assert logins == [str(folder)]
	assert [(account.name, account.config) for account in Pool.load(data / "accounts.toml").accounts] == [
		("default", None), ("pro", folder),
	]


def test_the_guide_adds_an_openai_compatible_api_run_by_codex_with_its_key_left_in_the_environment(
	data: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(setup.shutil, "which", found)
	folder = data / "codex-local"
	answer(monkeypatch, "openai", "local", "http://127.0.0.1:8000/v1", "qwen3", "", str(folder), "no")

	setup.guide_accounts(asking=True)
	added = Pool.load(data / "accounts.toml").accounts[-1]
	assert (added.name, added.engine, added.config) == ("local", "codex", folder)
	profile = tomllib.loads((folder / "config.toml").read_text(encoding="utf-8"))
	assert profile["model_providers"]["local"] == {
		"name": "local", "base_url": "http://127.0.0.1:8000/v1", "env_key": "LOCAL_API_KEY",
	}



@pytest.mark.skipif(sys.platform == "win32", reason="Windows ignores the mode")
def test_a_secret_is_readable_by_its_user_alone_even_over_a_file_open_to_all(data: Path) -> None:
	token = data / "runner.token"
	token.write_text("old", encoding="utf-8")
	token.chmod(0o644)
	setup.write_secret(token, "new")
	assert (token.read_text(encoding="utf-8"), token.stat().st_mode & 0o777) == ("new", 0o600)


def test_the_applications_she_may_act_in_are_written_as_toml_whatever_their_names(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	(data / "config.toml").write_text(config.DEFAULTS.read_text(encoding="utf-8"), encoding="utf-8")
	config.save_setting("apps", '{ "odd \\"name\\".exe" = "read" }', data / "config.toml")
	run(monkeypatch, "--mode", "app", "--claude-desktop")
	assert config.Config.load().apps == {'odd "name".exe': "read", "claude.exe": "act"}



def test_public_networks_need_a_confirmation_and_the_whole_internet_never_passes(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	public = ("--mode", "hub", "--url", "https://hub.test:8443", "--listen", "203.0.113.7")
	with pytest.raises(SystemExit):
		run(monkeypatch, *public, "--network", "203.0.113.0/24")
	assert not (data / "hub.toml").exists()

	run(monkeypatch, *public, "--network", "203.0.113.0/24", "--allow-public-network")
	assert HubSettings.load(data / "hub.toml").networks == ("203.0.113.0/24",)

	for everything in ("0.0.0.0/0", "::/0"):
		with pytest.raises(SystemExit):
			run(monkeypatch, *public, "--network", everything, "--allow-public-network")


def test_only_private_addresses_give_a_guessed_network(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	run(monkeypatch, "--mode", "hub", "--url", "https://hub.test:8443", "--listen", "203.0.113.7", "--listen", "10.8.0.1")
	assert HubSettings.load(data / "hub.toml").networks == ("10.8.0.0/24",)


def test_a_list_of_hub_toml_written_as_a_string_is_refused_with_its_key_named(tmp_path: Path) -> None:
	file = tmp_path / "hub.toml"
	file.write_text('listen = "10.8.0.1"\n', encoding="utf-8")
	with pytest.raises(ValueError, match="listen"):
		HubSettings.load(file)

