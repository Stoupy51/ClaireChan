""" Keeps Claude Code up to date on each machine that runs it, so that its newest models are offered. """
# Imports
import logging
import subprocess
import time
from collections.abc import Callable
from typing import NoReturn

from clairechan.claude_code import PROBE_FLAGS, catalog, environment

# Constants
LOG: logging.Logger = logging.getLogger("clairechan.updates")
CHECK_S: int = 3600
""" Seconds between two checks. """
COMMAND: tuple[str, ...] = ("claude", "update")
""" Follows the release channel and the `minimumVersion` of the user's settings. """
TIMEOUT_S: int = 900


# Functions
def follow(tell: Callable[[], object], checked: Callable[[], object] = lambda: None) -> NoReturn:
	""" Updates Claude Code now and then every hour.

	Its models are read after each check, as just after an update Claude Code may still list those of the version before.

	Args:
		tell:    Called when the versions of the models changed.
		checked: Called once each update is done, before the models are read.
	"""
	while True:
		known = catalog.versions()
		update()
		try:
			checked()
		except (OSError, subprocess.TimeoutExpired) as error:
			LOG.warning("Claude Code was not checked: %s", error)
		if catalog.refresh() != known:
			tell()
		time.sleep(CHECK_S)


def update() -> None:
	try:
		done = subprocess.run(
			COMMAND, env=environment(), capture_output=True, text=True, encoding="utf-8", errors="replace",
			timeout=TIMEOUT_S, creationflags=PROBE_FLAGS, check=False,
		)
	except (OSError, subprocess.TimeoutExpired) as error:
		LOG.warning("Claude Code did not update: %s", error)
		return
	if done.returncode:
		LOG.warning("Claude Code did not update: %s", (done.stderr or done.stdout).strip())

