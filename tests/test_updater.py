""" Following a branch: a clone follows its remote only on that branch with nothing of its own, on real git repositories. """
# Imports
import logging
import shutil
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

from clairechan import launcher, updater
from clairechan.hub import cli
from clairechan.hub.settings import HubSettings
from clairechan.hub.store import Store
from clairechan.updater import git, update

# Constants
SYNC: tuple[str, ...] = (sys.executable, "-c", "open('synced', 'w').write('yes')")
""" Stands for `uv sync`: leaves a file in the folder it ran in. """


# Classes
class RestartedError(Exception):
	""" Stands for systemd stopping the hub to start it again. """


# Functions
def commit(repository: Path, name: str, text: str = "x") -> None:
	(repository / name).write_text(text, encoding="utf-8")
	git(repository, "add", name)
	git(repository, "-c", "user.name=T", "-c", "user.email=t@t", "-c", "commit.gpgsign=false", "commit", "--quiet", "-m", name)


def clone(source: Path, target: Path) -> Path:
	git(source, "clone", "--quiet", str(source), str(target))
	return target


@pytest.fixture
def remote(tmp_path: Path) -> Path:
	""" A bare remote holding `master`, written to by the clone `author`. """
	bare = tmp_path / "remote.git"
	git(tmp_path, "init", "--quiet", "--bare", "--initial-branch=master", str(bare))
	author = clone(bare, tmp_path / "author")
	git(author, "checkout", "--quiet", "-b", "master")
	commit(author, "first")
	git(author, "push", "--quiet", "origin", "master")
	return bare


@pytest.fixture
def author(tmp_path: Path) -> Path:
	return tmp_path / "author"


@pytest.fixture
def local(remote: Path, tmp_path: Path) -> Path:
	""" The app's clone, with an identity of its own for the commits it makes, such as a revert: a CI runner has none. """
	local = clone(remote, tmp_path / "local")
	git(local, "config", "user.name", "T")
	git(local, "config", "user.email", "t@t")
	git(local, "config", "commit.gpgsign", "false")
	return local


def publish(author: Path, name: str, text: str = "x") -> None:
	commit(author, name, text)
	git(author, "push", "--quiet", "origin", "master")


def merge_published(author: Path, name: str, *signing: str) -> None:
	""" Merges a branch holding one unsigned commit with a merge commit, as GitHub merges a pull request without squash. """
	git(author, "checkout", "--quiet", "-b", "topic")
	commit(author, name)
	git(author, "checkout", "--quiet", "master")
	git(author, "-c", "user.name=T", "-c", "user.email=t@t", *signing, "merge", "--quiet", "--no-ff", "-m", "Merge topic", "topic")
	git(author, "push", "--quiet", "origin", "master")


# Tests
def test_an_empty_branch_runs_no_command_at_all(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
	def forbidden(*arguments: object, **options: object) -> None:
		raise AssertionError("a command ran")

	monkeypatch.setattr(subprocess, "run", forbidden)
	assert not update(tmp_path, "")


def test_a_clean_clone_on_the_branch_pulls_new_commits_and_syncs_only_when_the_lock_changed(
	local: Path, author: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(updater, "LOCKED_WHILE_RUNNING", False)
	assert not update(local, "master", SYNC, verify=False)

	publish(author, "second")
	assert update(local, "master", SYNC, verify=False)
	assert (local / "second").exists()
	assert not (local / "synced").exists()
	assert not update(local, "master", SYNC, verify=False)

	publish(author, "uv.lock", "new")
	assert update(local, "master", SYNC, verify=False)
	assert (local / "synced").exists()


def test_it_skips_another_branch_a_dirty_tree_and_commits_of_its_own(local: Path, author: Path) -> None:
	publish(author, "second")

	(local / "first").write_text("edited", encoding="utf-8")
	assert not update(local, "master", SYNC, verify=False)
	git(local, "checkout", "--quiet", "--", "first")

	commit(local, "mine")
	assert not update(local, "master", SYNC, verify=False)
	assert not (local / "second").exists()
	git(local, "reset", "--quiet", "--hard", "HEAD~1")

	git(local, "checkout", "--quiet", "-b", "topic")
	assert not update(local, "master", SYNC, verify=False)
	assert not (local / "second").exists()


def test_an_app_installed_as_a_package_follows_no_branch(
	local: Path, author: Path, tmp_path: Path, caplog: pytest.LogCaptureFixture,
) -> None:
	publish(author, "second")
	installed = tmp_path / "installed"
	shutil.copytree(local, installed, ignore=shutil.ignore_patterns(".git"))
	with caplog.at_level(logging.INFO, logger=updater.LOG.name):
		assert not update(installed, "master", SYNC, verify=False)
	assert "installed as a package" in caplog.text
	assert not (installed / "second").exists()
	assert not (installed / "synced").exists()


def test_untracked_files_do_not_stop_it_and_a_remote_that_is_gone_is_skipped(local: Path, author: Path, remote: Path) -> None:
	publish(author, "second")
	(local / "notes.txt").write_text("mine", encoding="utf-8")
	assert update(local, "master", SYNC, verify=False)

	remote.rename(remote.with_name("gone.git"))
	author_head = git(author, "rev-parse", "HEAD")
	assert git(local, "rev-parse", "HEAD") == author_head
	publish_to_nowhere = update(local, "master", SYNC, verify=False)
	assert not publish_to_nowhere


def test_a_pulled_commit_that_breaks_the_app_is_put_aside_like_the_sessions_change(local: Path, author: Path) -> None:
	since = git(local, "rev-parse", "HEAD")
	publish(author, "broken.py", "x")
	assert update(local, "master", SYNC, verify=False)

	launcher.set_aside([str(local / "broken.py")], since)
	assert not (local / "broken.py").exists()
	assert "Revert" in git(local, "log", "-1", "--format=%s")
	assert not update(local, "master", SYNC, verify=False), "reverted commits are the user's to sort out, not pulled over"


def test_new_dependencies_wait_for_the_app_to_be_closed_where_it_holds_its_venv(
	local: Path, author: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	monkeypatch.setattr(updater, "LOCKED_WHILE_RUNNING", True)
	publish(author, "uv.lock", "new")
	assert not update(local, "master", SYNC, verify=False)
	assert not (local / "uv.lock").exists()
	assert not (local / "synced").exists()


def test_a_hub_whose_code_does_not_load_still_pulls_its_fix_and_restarts(
	local: Path, author: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
	""" A change that breaks the import of the hub's server must not keep the hub from pulling the change that fixes it. """
	restarted: list[str] = []

	def systemctl(command: list[str], *, check: bool) -> None:
		restarted.append(command[-1])
		if command[2] == "restart":
			raise RestartedError

	def check_at_once(seconds: float) -> None:
		""" Stands for the wait between two checks of the branch. """

	publish(author, "fix")
	monkeypatch.setitem(sys.modules, "clairechan.hub.server", None)
	monkeypatch.setattr(cli, "ROOT", local)
	monkeypatch.setattr(cli, "subprocess", SimpleNamespace(run=systemctl))
	monkeypatch.setattr(cli, "time", SimpleNamespace(sleep=check_at_once))
	settings = HubSettings(update_branch="master", update_verify_signatures=False)
	with pytest.raises(RestartedError):
		cli.serve_hub(Store(tmp_path / "hub.db", 0), settings, ["127.0.0.1"], 0, tmp_path)
	assert (local / "fix").exists()
	assert restarted == [cli.RUNNER_SERVICE, cli.SERVICE]


def test_a_signed_merge_brings_the_unsigned_commits_of_its_branch(local: Path, author: Path, tmp_path: Path) -> None:
	""" GitHub signs the merge commit of a pull request merged without squash, and not the commits of its branch. """
	key = tmp_path / "key"
	subprocess.run(["ssh-keygen", "-q", "-t", "ed25519", "-N", "", "-C", "t@t", "-f", str(key)], check=True)
	(tmp_path / "signers").write_text(f"t@t {key.with_suffix('.pub').read_text()}", encoding="utf-8")
	git(local, "config", "gpg.ssh.allowedSignersFile", str(tmp_path / "signers"))

	merge_published(author, "moved", "-c", "gpg.format=ssh", "-c", f"user.signingkey={key}", "-c", "commit.gpgsign=true")
	assert update(local, "master", SYNC)
	assert (local / "moved").exists()


def test_unsigned_commits_are_not_pulled_unless_signatures_are_not_verified(local: Path, author: Path) -> None:
	publish(author, "second")
	assert not update(local, "master", SYNC)
	assert not (local / "second").exists()
	assert update(local, "master", SYNC, verify=False)
	assert (local / "second").exists()

