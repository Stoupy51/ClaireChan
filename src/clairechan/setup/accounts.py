""" The Claude and OpenAI accounts a conversation may go to. """
# Imports
import getpass
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import stouputils as stp

from clairechan import setup
from clairechan.conversations import accounts
from clairechan.conversations.accounts import DEFAULT, Pool
from clairechan.hub.cli import RUNNER_SERVICE

# Constants
CODEX_CLI: str = "https://learn.chatgpt.com/docs/codex/cli"
""" Where the Codex CLI, which runs the accounts of an OpenAI-compatible API, is installed from. """
SERVER_DATA: str = ".local/share/ClaireChan"
""" `paths.APP_DATA` on a Linux server, from its home folder: where its runner reads `accounts.toml`. """


# Functions
def guide_accounts(*, asking: bool) -> None:
	""" Adds the accounts a conversation goes to once another nears its limits:
	Claude ones, each signed in from a folder of its own, or an OpenAI-compatible API, which Codex runs. """
	if not asking:
		return
	names = ", ".join(f"{account.name} ({account.engine})" for account in Pool.load(accounts.FILE).accounts)
	stp.info(f"Her accounts: {names}. A new conversation goes to another one once an account nears its limits.")
	question = "Add an account: claude, openai for an OpenAI-compatible API, or no"
	while (kind := setup.ask(question, "no").lower()) in ("claude", "openai"):
		if entry := claude_account() if kind == "claude" else openai_account():
			add_account(entry)


def add_account(entry: str) -> None:
	""" Appends an account to `accounts.FILE`, which first gets the default one: a file lists all the accounts there are. """
	if not accounts.FILE.exists():
		accounts.FILE.parent.mkdir(parents=True, exist_ok=True)
		accounts.FILE.write_text(account_entry(name=DEFAULT), encoding="utf-8")
	with accounts.FILE.open("a", encoding="utf-8") as file:
		file.write(entry)
	stp.info(f"Added to {accounts.FILE}")


def claude_account() -> str:
	""" A Claude account, signed in from a folder of its own, with a `claude setup-token` login on a server nobody signs in to. """
	name = setup.ask("Its name", "pro")
	folder = Path(setup.ask("The folder Claude Code keeps its login in", f"~/.claude-{name}")).expanduser()
	folder.mkdir(parents=True, exist_ok=True)
	if shutil.which("claude"):
		stp.progress(f"Claude Code opens its sign-in page: sign in with the account {name}.")
		subprocess.run(["claude", "auth", "login"], env=os.environ | {"CLAUDE_CONFIG_DIR": str(folder)}, check=False)
	else:
		stp.warning(f'Install Claude Code, then sign in with CLAUDE_CONFIG_DIR="{folder}" claude auth login')
	if sys.platform == "win32":
		give_to_server(name, folder)
		return account_entry(name=name, config=folder.as_posix())
	token = setup.ask("File of its claude setup-token login, which lasts on a server (empty: none)", "")
	return account_entry(name=name, config=folder.as_posix(), token_file=token)


def give_to_server(name: str, folder: Path) -> None:
	""" Signs the account in on the server whose runner goes on while the PC is off.
	A `claude setup-token` login made here goes there over SSH, and the server's `accounts.toml` lists it. """
	server = setup.ask("The server whose runner uses it too, as user@host for ssh (empty: none)", "")
	if not server:
		return
	options = setup.ask("Its ssh options, such as -i ~/.ssh/key", "").split()

	stp.progress(f"Claude Code opens its sign-in page for a login that lasts a year: sign in with the account {name} again.")
	subprocess.run(["claude", "setup-token"], env=os.environ | {"CLAUDE_CONFIG_DIR": str(folder)}, check=False)
	if not (secret := getpass.getpass("Paste the token it printed (hidden, Enter to skip): ").strip()):
		return

	if subprocess.run(["ssh", *options, server, server_script(name)], input=secret, text=True, check=False).returncode:
		stp.warning(f"The server did not take the account {name}: add it there with clairechan-setup")
	else:
		stp.info(f"The account {name} is signed in on {server}, whose runner started again")


def server_script(name: str) -> str:
	""" The shell commands that keep the token read from their input on the server, list its account and restart its runner.
	An account the server lists already keeps its entry, with the new token.

	>>> server_script("pro").split(" && ")[3]
	'cat > tokens/pro.token'
	"""
	listed = f"name = {json.dumps(name)}"
	entry = account_entry(name=name, token_file=f"~/{SERVER_DATA}/tokens/{name}.token")
	return " && ".join([
		f'umask 077 && mkdir -p "$HOME/{SERVER_DATA}/tokens" && cd "$HOME/{SERVER_DATA}"',
		f"cat > tokens/{shlex.quote(name + '.token')}",
		f"{{ test -f accounts.toml || printf %s {shlex.quote(account_entry(name=DEFAULT))} > accounts.toml; }}",
		f"{{ grep -qxF {shlex.quote(listed)} accounts.toml || printf %s {shlex.quote(entry)} >> accounts.toml; }}",
		f"{{ systemctl --user try-restart {RUNNER_SERVICE} || true; }}",
	])


def openai_account() -> str:
	""" An OpenAI-compatible API, run by Codex from a folder of its own whose config names the API. Its key stays in the
	environment variable the user sets, never in a file. """
	if not shutil.which("codex"):
		stp.warning(f"Codex runs these accounts: install its CLI first, {CODEX_CLI}")
	name = setup.ask("Its name", "openai")
	base_url = setup.ask("The API's base URL, which must offer the Responses API, as Codex speaks no other", "https://api.openai.com/v1")
	model = setup.ask("The model it answers with", "")
	if not model:
		stp.warning("No model: no account added")
		return ""

	question = "The environment variable you set with its API key, never written here"
	key = setup.ask(question, f"{re.sub(r'\W', '_', name).upper()}_API_KEY")
	folder = Path(setup.ask("Codex's folder for it, its CODEX_HOME", f"~/.codex-{name}")).expanduser()

	profile = folder / "config.toml"
	if profile.exists():
		stp.warning(f"{profile} exists already: it is kept as it is")
	else:
		folder.mkdir(parents=True, exist_ok=True)
		profile.write_text(codex_profile(name, base_url, model, key), encoding="utf-8")
	stp.info(f"Set {key} where the runner starts, as Codex reads the key from the environment")
	return account_entry(name=name, engine="codex", config=folder.as_posix())


def account_entry(**fields: str) -> str:
	""" An `[[account]]` table of `accounts.FILE`, without its empty fields.

	>>> print(account_entry(name="pro", config="C:/Users/me/.claude-pro", token_file=""), end="")
	<BLANKLINE>
	[[account]]
	name = "pro"
	config = "C:/Users/me/.claude-pro"
	"""
	return "\n[[account]]\n" + "".join(f"{key} = {json.dumps(value)}\n" for key, value in fields.items() if value)


def codex_profile(name: str, base_url: str, model: str, key: str) -> str:
	""" The `config.toml` of a Codex folder that answers with `model` of an OpenAI-compatible API, its key read from `key`.

	>>> print(codex_profile("local ai", "http://127.0.0.1:8000/v1", "qwen3", "LOCAL_AI_API_KEY"), end="")
	model = "qwen3"
	model_provider = "local_ai"
	<BLANKLINE>
	[model_providers.local_ai]
	name = "local ai"
	base_url = "http://127.0.0.1:8000/v1"
	env_key = "LOCAL_AI_API_KEY"
	"""
	provider = re.sub(r"\W", "_", name)
	return (
		f"model = {json.dumps(model)}\nmodel_provider = {json.dumps(provider)}\n\n[model_providers.{provider}]\n"
		f"name = {json.dumps(name)}\nbase_url = {json.dumps(base_url)}\nenv_key = {json.dumps(key)}\n"
	)

