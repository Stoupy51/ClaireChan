""" Follows a git branch: fetches it and fast-forwards the repository when that is safe, for the app and for the hub.

It changes the files only, so that what already runs applies them: the app reloads its changed code once its session is idle,
and the hub restarts its service.
"""
# Imports
import logging
import os
import subprocess
import sys
from collections.abc import Sequence
from pathlib import Path

from clairechan.claude_code import NO_WINDOW

# Constants
LOG = logging.getLogger("clairechan.updater")
CHECK_S: int = 60
""" Seconds between two checks of the followed branch. """
GIT_S: int = 20
""" Seconds a local git command may take. """
FETCH_S: int = 90
""" Seconds the fetch and the pull, which reach the network, may take. """
SYNC_S: int = 900
""" Seconds the installation of the dependencies may take. """
LOW_PRIORITY: int = getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0)
""" Has the installation of the dependencies leave the CPU to the user's programs on Windows. """
LOCK: str = "uv.lock"
LOCKED_WHILE_RUNNING: bool = sys.platform == "win32"
""" Whether the running app holds its venv's files, as Windows does with loaded DLLs, so that `sync` cannot replace them. """


# Functions
def git(repository: Path, *arguments: str, timeout: int = GIT_S) -> str:
	""" The output of a git command run in the repository, which never asks for a password.

	Raises:
		subprocess.CalledProcessError: The command failed.
		subprocess.TimeoutExpired: The command took longer than `timeout`.
	"""
	run = subprocess.run(
		["git", *arguments], cwd=repository, capture_output=True, text=True, check=True, timeout=timeout,
		creationflags=NO_WINDOW, env=os.environ | {"GIT_TERMINAL_PROMPT": "0"},
	)
	return run.stdout.strip()


def update(repository: Path, branch: str, sync: Sequence[str] = ("uv", "sync"), *, verify: bool = True) -> bool:
	""" Brings the repository up to date with the branch it follows, when it is on that branch with nothing of its own.

	Anything else is left as it is, with one line in the log: another branch, uncommitted changes, commits that are not on the remote,
	a branch that cannot be fast-forwarded, a remote that does not answer, and with `verify` a new commit whose signature git cannot
	verify with this machine's keys (gpg's, or `gpg.ssh.allowedSignersFile`'s). `sync` runs only when the lock file changed.

	Args:
		repository: A folder of the git repository.
		branch: The branch to follow, empty to follow none, which runs no command at all.
		sync: The command that installs the dependencies, run in the repository.
		verify: Whether each new commit of the branch itself, not of a branch it merged, must carry a signature git accepts.

	Returns:
		Whether new commits were pulled.
	"""
	if not branch:
		return False
	if not (repository / ".git").exists():
		LOG.info("Update of %s skipped: %s is no git clone, ClaireChan being installed as a package", branch, repository)
		return False
	try:
		return pull(repository, branch, sync, verify=verify)
	except (subprocess.CalledProcessError, subprocess.TimeoutExpired, OSError) as error:
		detail = (error.stderr or "").strip() if isinstance(error, subprocess.CalledProcessError) else error
		LOG.warning("Update of %s skipped, git or the dependencies failed: %s", branch, detail)
		return False


def pull(repository: Path, branch: str, sync: Sequence[str], *, verify: bool) -> bool:
	if (current := git(repository, "rev-parse", "--abbrev-ref", "HEAD")) != branch:
		LOG.info("Update skipped: on %s, not on the followed branch %s", current, branch)
		return False
	if git(repository, "status", "--porcelain", "--untracked-files=no"):
		LOG.info("Update skipped: the working tree has local changes")
		return False

	git(repository, "fetch", "--quiet", "origin", branch, timeout=FETCH_S)
	ahead, behind = (int(count) for count in git(repository, "rev-list", "--left-right", "--count", "HEAD...FETCH_HEAD").split())
	if ahead:
		LOG.info("Update skipped: %s local commits not on %s (%s to pull)", ahead, branch, behind)
		return False
	if not behind:
		return False

	if LOCKED_WHILE_RUNNING and LOCK in git(repository, "diff", "--name-only", "HEAD", "FETCH_HEAD").splitlines():
		LOG.warning("Update of %s skipped: new dependencies install only with the app closed (git pull, uv sync)", branch)
		return False

	if verify and (unsigned := unverified(repository)):
		LOG.warning("Update of %s skipped: commit %s has no signature this machine trusts (git verify-commit)", branch, unsigned)
		return False

	before = git(repository, "rev-parse", "HEAD")
	git(repository, "merge", "--ff-only", "--quiet", "FETCH_HEAD", timeout=FETCH_S)
	LOG.info("Updated %s: %s new commits", branch, behind)

	if LOCK in git(repository, "diff", "--name-only", before, "HEAD").splitlines():
		subprocess.run(
			list(sync), cwd=repository, check=True, capture_output=True, text=True, timeout=SYNC_S,
			creationflags=NO_WINDOW | LOW_PRIORITY,
		)
		LOG.info("Dependencies installed")
	return True


def unverified(repository: Path) -> str:
	""" The first commit of the branch between HEAD and FETCH_HEAD whose signature git does not verify, empty when all of them are.

	Only the branch's own commits are checked, its first parents.
	GitHub signs the merge commit of a pull request merged without squash, and not the commits of the merged branch. """
	for commit in git(repository, "rev-list", "--first-parent", "--reverse", "HEAD..FETCH_HEAD").split():
		try:
			git(repository, "verify-commit", commit)
		except subprocess.CalledProcessError:
			return commit
	return ""

