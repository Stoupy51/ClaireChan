""" The setup switches between the Windows app, the hub and both, again and again, without losing the hub's settings or tokens,
and guides the user through her accounts. """
# Imports
import os
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

import pytest
from msgspec.structs import replace

from clairechan import config, setup
from clairechan.conversations import accounts
from clairechan.conversations.accounts import Pool
from clairechan.hub import cli
from clairechan.hub_protocol.settings import HubSettings
from clairechan.setup import accounts as setup_accounts, app, hub

# Constants
APP: tuple[str, ...] = ("--mode", "app")
HUB: tuple[str, ...] = ("--mode", "both", "--url", "https://hub.test:8443")


def own_bash() -> str:
	""" A bash that runs in the test's environment, which on Windows is Git's.
	The `bash.exe` of System32 or WindowsApps, often first on the PATH, runs WSL: it ignores the test's HOME and folders. """
	found = shutil.which("bash") or ""
	if sys.platform != "win32" or not found:
		return found
	git = shutil.which("git")
	folders = Path(git).resolve().parents if git else ()
	return next((str(bash) for folder in folders if (bash := folder / "bin" / "bash.exe").is_file()), "")


BASH: str = own_bash()


# Fixtures
@pytest.fixture
def data(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
	""" Her data folder, with the voice and Claude Code steps left out: they download gigabytes and open Claude Code. """
	files = {"SETTINGS": "hub.toml", "PAUSED": "hub.off.toml", "RUNNER_TOKEN": "runner.token", "TERMINAL_TOKEN": "terminal.token"}
	for name, file in files.items():
		monkeypatch.setattr(hub, name, tmp_path / file)
	monkeypatch.setattr(setup, "SETTINGS", tmp_path / "hub.toml")
	monkeypatch.setattr(hub, "APP_DATA", tmp_path)
	monkeypatch.setattr(config, "USER_CONFIG", tmp_path / "config.toml")
	monkeypatch.setattr(accounts, "FILE", tmp_path / "accounts.toml")
	monkeypatch.setattr(cli, "DATABASE", tmp_path / "hub.db")
	monkeypatch.setattr(app, "prepare_voice", lambda: None)
	monkeypatch.setattr(app, "prepare_claude", lambda: None)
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
	assert hub.issued_for(runner) == ("https://hub.test:8443", "server")
	run(monkeypatch, "--mode", "both", *served)
	assert hub.issued_for(runner) == ("https://hub.test:8443", "pc")
	assert terminal.read_text(encoding="utf-8") == paired[1]

	run(monkeypatch, "--mode", "both", "--url", "https://elsewhere.test:8443")
	assert not runner.exists()
	runner.write_text("by hand", encoding="utf-8")
	run(monkeypatch, "--mode", "both")
	assert hub.issued_for(runner) == ("https://elsewhere.test:8443", "pc")

	def pasting(_prompt: str) -> str:
		return " pasted "

	monkeypatch.setattr(hub.getpass, "getpass", pasting)
	hub.take_token("https://third.test:8443", asking=True)
	assert (runner.read_text(encoding="utf-8"), hub.issued_for(runner)) == ("pasted", ("https://third.test:8443", "pc"))


def test_hub_on_another_machine_writes_its_url_and_keeps_the_wsl_runner(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	run(monkeypatch, "--mode", "both", "--url", "https://hub.test:8443/", "--wsl")
	assert HubSettings.load(data / "hub.toml") == HubSettings("https://hub.test:8443", wsl=True)
	assert not (data / "runner.token").exists()
	run(monkeypatch, "--mode", "both")
	assert HubSettings.load(data / "hub.toml").wsl


@pytest.mark.parametrize(("runs", "expected"), [
	([], {"remote_control": True}),
	([(*APP, "--no-remote-control")], {"remote_control": False}),
	([(*APP, "--no-remote-control"), (*APP, "--remote-control")], {"remote_control": True}),
	([(*HUB, "--no-remote-control")], {"remote_control": False}),
	([(*APP, "--no-voice", "--no-wake-phrase")], {"voice": False, "wake_phrase": False}),
	([(*APP, "--no-voice", "--no-wake-phrase"), (*APP, "--voice")], {"voice": True, "wake_phrase": False}),
], ids=["remote by default", "no remote", "remote back", "no remote and a hub", "no voice", "voice back"])
def test_a_flag_writes_its_key_of_the_config_and_an_absent_one_leaves_it(
	data: Path, monkeypatch: pytest.MonkeyPatch, runs: list[tuple[str, ...]], expected: dict[str, bool],
) -> None:
	for arguments in runs:
		run(monkeypatch, *arguments)
	settings = config.Config.load()
	assert {key: getattr(settings, key) for key in expected} == expected


def test_the_config_goes_where_its_variable_says(data: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	elsewhere = data / "repository" / "claire" / "config.toml"
	monkeypatch.setenv("CLAIRECHAN_CONFIG", str(elsewhere))
	monkeypatch.setattr(config, "USER_CONFIG", config.user_config())
	run(monkeypatch, "--mode", "app", "--no-remote-control")
	assert "remote_control = false" in elsewhere.read_text(encoding="utf-8")
	assert not (data / "config.toml").exists()


@pytest.mark.parametrize(("before", "runs", "expected"), [
	("", [("--claude-desktop",), ("--no-claude-desktop",)], {"claude.exe": None, "firefox.exe": "read"}),
	('{ "claude.exe" = "read" }', [()], {"claude.exe": "read"}),
	('{ "odd \\"name\\".exe" = "read" }', [("--claude-desktop",)], {'odd "name".exe': "read", "claude.exe": "act"}),
], ids=["let in then out keeping the others", "only read stays read", "odd names stay valid toml"])
def test_the_applications_she_may_act_in_follow_the_claude_desktop_flag(
	data: Path, monkeypatch: pytest.MonkeyPatch, before: str, runs: list[tuple[str, ...]], expected: dict[str, str | None],
) -> None:
	if before:
		(data / "config.toml").write_text(config.DEFAULTS.read_text(encoding="utf-8"), encoding="utf-8")
		config.save_setting("apps", before, data / "config.toml")
	for flags in runs:
		run(monkeypatch, *APP, *flags)
	apps = config.Config.load().apps
	assert {name: apps.get(name) for name in expected} == expected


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

	monkeypatch.setattr(setup_accounts.shutil, "which", found)
	monkeypatch.setattr(setup_accounts.subprocess, "run", login)
	monkeypatch.setattr(setup_accounts.sys, "platform", "win32")
	folder = data / "claude-pro"
	answer(monkeypatch, "claude", "pro", str(folder), "", "no")

	setup_accounts.guide_accounts(asking=True)
	assert logins == [str(folder)]
	assert [(account.name, account.config) for account in Pool.load(data / "accounts.toml").accounts] == [
		("default", None), ("pro", folder),
	]


@pytest.mark.skipif(not BASH, reason="the server's commands run in bash")
def test_a_claude_account_added_on_the_pc_is_signed_in_on_the_server_with_a_lasting_token(
	data: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	server_home = tmp_path / "server"
	server_home.mkdir()
	commands: list[list[str]] = []
	real_run = subprocess.run

	def run(command: list[str], *, check: bool, input: str = "", **_options: object) -> subprocess.CompletedProcess[str]:
		commands.append(command)
		if command[0] != "ssh":
			return subprocess.CompletedProcess(command, 0)
		server = os.environ | {"HOME": server_home.as_posix()}
		return real_run([BASH, "-c", command[-1]], input=input, text=True, env=server, check=check)

	monkeypatch.setattr(setup_accounts.subprocess, "run", run)
	monkeypatch.setattr(setup_accounts.sys, "platform", "win32")
	monkeypatch.setattr(setup_accounts.getpass, "getpass", lambda _prompt="": "sk-ant-oat01-secret")
	answer(monkeypatch, "pro", str(data / "claude-pro"), "me@vps", "-i ~/.ssh/claire")
	setup_accounts.claude_account()
	answer(monkeypatch, "pro", str(data / "claude-pro"), "me@vps", "")
	setup_accounts.claude_account()

	sent = [command[:-1] for command in commands if command[0] == "ssh"]
	assert sent == [["ssh", "-i", "~/.ssh/claire", "me@vps"], ["ssh", "me@vps"]]
	server_data = server_home / setup_accounts.SERVER_DATA
	assert (server_data / "tokens" / "pro.token").read_text(encoding="utf-8") == "sk-ant-oat01-secret"
	token = Path(f"~/{setup_accounts.SERVER_DATA}/tokens/pro.token").expanduser()
	listed = Pool.load(server_data / "accounts.toml").accounts
	assert [(account.name, account.token) for account in listed] == [("default", None), ("pro", token)]


def test_the_guide_adds_an_openai_compatible_api_run_by_codex_with_its_key_left_in_the_environment(
	data: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(setup_accounts.shutil, "which", found)
	folder = data / "codex-local"
	answer(monkeypatch, "openai", "local", "http://127.0.0.1:8000/v1", "qwen3", "", str(folder), "no")

	setup_accounts.guide_accounts(asking=True)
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
	hub.write_secret(token, "new")
	assert (token.read_text(encoding="utf-8"), token.stat().st_mode & 0o777) == ("new", 0o600)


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
	with pytest.raises(ValueError, match=r"hub\.toml: .*\$\.listen"):
		HubSettings.load(file)

