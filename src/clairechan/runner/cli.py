""" Connect one named runner to the hub. """
import argparse
import asyncio
import logging
import os
import threading

from clairechan.claude_code import updates
from clairechan.conversations.accounts import Pool
from clairechan.conversations.copies import Rules
from clairechan.engines.codex_process import account_list
from clairechan.hub_protocol.connection import serve
from clairechan.hub_protocol.settings import RUNNER_TOKEN, SETTINGS, HubSettings, read_token
from clairechan.runner.client import Runner


# Functions
def main() -> None:
	parser = argparse.ArgumentParser(prog="clairechan-runner", description=__doc__)
	parser.add_argument("machine", help="The name its token was paired with: pc or server.")
	parser.add_argument("--hub", help=f"The hub's URL, that of {SETTINGS} when not given.")
	parser.add_argument("--model", default="opus")
	arguments = parser.parse_args()
	logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
	# Popped, so that neither the agents nor the commands they run inherit it
	token = os.environ.pop("CLAIRECHAN_TOKEN", "") or read_token()
	if not token:
		raise SystemExit(f"No token: set CLAIRECHAN_TOKEN or write it in {RUNNER_TOKEN}")
	settings = HubSettings(arguments.hub) if arguments.hub else HubSettings.load()
	if not settings.url:
		raise SystemExit(f"No hub URL in {SETTINGS}: run clairechan-setup --mode hub")
	rules = Rules(settings.own_remotes, settings.never_copied, settings.private_tools)
	pool = Pool.load().share_config()
	runner = Runner(arguments.machine, arguments.model, pool, rules, permission_wait_s=settings.permission_wait_s)

	def tell_models() -> None:
		if runner.loop:
			asyncio.run_coroutine_threadsafe(runner.send(account_list(pool)), runner.loop)

	threading.Thread(target=updates.follow, args=(tell_models,), daemon=True).start()
	asyncio.run(serve(runner, settings.runners, token))

