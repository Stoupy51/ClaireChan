""" Setup, run with `uv run clairechan-setup` and again whenever you want another mode: the Windows app, the hub, or both,
the machines that run her conversations, how she runs Claude Code, her voice, how you speak to her and her accounts.
It also prepares Whisper, the CPU's wake phrase spotter, her voice and Claude Code.

Without arguments in a terminal, it asks. With `--mode` or without a terminal, as an agent runs it, it asks nothing.
"""
# Imports
import argparse
import getpass
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tomllib
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import urlsplit

import stouputils as stp

from clairechan import config
from clairechan.claude_code import HOME, trust
from clairechan.config import Config, save_setting
from clairechan.console import enable_colors
from clairechan.conversations import accounts
from clairechan.conversations.accounts import DEFAULT, Pool
from clairechan.hub_protocol.settings import SETTINGS, HubSettings
from clairechan.paths import APP_DATA

# Constants
MODES: dict[str, str] = {
	"app": "Windows app: her voice and her avatar on this PC, nothing reachable from elsewhere.",
	"both": "Windows app and hub: the same, followed and driven from another device too, through a hub here or on a server.",
	"hub": "Hub only: this machine serves the hub to your devices, and may run conversations, without her voice app.",
}
PAUSED: Path = APP_DATA / "hub.off.toml"
""" Where the Windows app mode puts the hub's settings aside, read again as defaults when a hub mode comes back. """
CLAUDE_DESKTOP: str = "claude.exe"
""" The program of the Claude Desktop app, whose Code conversations she may write in through its window, as the user would. """
RUNNER_TOKEN: Path = APP_DATA / "runner.token"
TERMINAL_TOKEN: Path = APP_DATA / "terminal.token"
PRIVATE_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = tuple(
	ipaddress.ip_network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")
)
""" The networks no host of the Internet is on: RFC 1918's, the shared space of CGNAT and VPNs such as Tailscale, IPv6's ULA. """
CODEX_CLI: str = "https://learn.chatgpt.com/docs/codex/cli"
""" Where the Codex CLI, which runs the accounts of an OpenAI-compatible API, is installed from. """


# Classes
@dataclass(frozen=True)
class Choices:
	""" The flags of the command line, and whether the setup asks the user for those left out. """
	parser: argparse.ArgumentParser
	arguments: argparse.Namespace
	asking: bool

	def decide(self, flag: str, question: str, *, current: bool) -> bool:
		""" The switch `flag` given on the command line, else the answer to `question` when asking, else what it is now. """
		given: bool | None = getattr(self.arguments, flag)
		if given is not None:
			return given
		if self.asking:
			return ask(f"{question} (y/n)?", "y" if current else "n").lower().startswith("y")
		return current

	def branch(self, current: str) -> str:
		""" The branch to follow: the one given, else the answer when asking, else the current one, empty for none. """
		given: str | None = self.arguments.update_branch
		if given is None and self.asking:
			answer = ask("Follow a git branch to update herself every minute, such as main (empty: no)", current or "no")
			given = "" if answer.lower() in ("n", "no") else answer
		return current if given is None else given.strip()


# Functions
def main() -> None:
	enable_colors()
	choices = parse()
	mode = choices.arguments.mode or (choose_mode() if choices.asking else current_mode())
	if mode == "hub":
		set_up_server(choices)
		return
	if mode == "both":
		set_up_hub(choices, server=False)
	else:
		pause_hub()
	set_up_app(choices)


def parse() -> Choices:
	parser = argparse.ArgumentParser("clairechan-setup", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
	parser.add_argument("--mode", choices=MODES, help="The mode to switch to, kept as it is when not given without a terminal.")
	parser.add_argument(
		"--url", help="Where this machine reaches the hub, such as https://claire.example.org:8443, needed without a terminal "
		"until one is set. A hub served here goes on being served under a new URL on the same host, while a URL on another host "
		"without --listen means the hub now runs on that host.",
	)
	parser.add_argument("--listen", action="append", help="An address the hub listens on, when it runs here, repeated for several.")
	parser.add_argument(
		"--network", action="append", help="A network the hub answers, such as 10.8.0.0/24. Repeat it for several. "
		"Without it, the /24 of each private address it listens on.",
	)
	parser.add_argument(
		"--allow-public-network", action="store_true",
		help="Accepts a --network outside the private ranges without asking, which other hosts of the Internet may be on.",
	)
	parser.add_argument("--tls", type=Path, help="The folder of the hub's certificate, fullchain.pem and privkey.pem.")
	switches = {
		"--runner": "With --mode hub, runs conversations on this machine too, with its own accounts.",
		"--wsl": "With --mode both, has the app start a runner in WSL beside itself.",
		"--phone-voice": "With a hub here, says her replies in Japanese on the phone, through an AivisSpeech Engine on this machine.",
		"--remote-control": "Runs each conversation as a claude --remote-control, which claude.ai lists, not a headless one.",
		"--claude-desktop": "Lets her write in Claude Desktop's conversations through its window.",
		"--voice": "Says her replies aloud on this PC, in Japanese.",
		"--wake-phrase": "Listens for the wake phrase besides the push to talk keys.",
	}
	for switch, help_text in switches.items():
		parser.add_argument(switch, action=argparse.BooleanOptionalAction, help=f"{help_text} Kept as it is when not given.")
	parser.add_argument(
		"--update-branch", metavar="BRANCH",
		help="The git branch to follow to update itself every minute, such as main, or an empty string to follow none. "
		"With --mode hub, the hub's folder follows it and restarts its service. Kept as it is when not given.",
	)
	arguments = parser.parse_args()
	return Choices(parser, arguments, asking=arguments.mode is None and sys.stdin.isatty())


def current_mode() -> str:
	""" The mode the files show: a hub's settings mean the app and the hub, or the hub alone off Windows, where the app cannot run. """
	if not HubSettings.load(SETTINGS).url:
		return "app"
	return "both" if sys.platform == "win32" else "hub"


def choose_mode() -> str:
	current = current_mode()
	for number, (mode, description) in enumerate(MODES.items(), 1):
		print(f"  {number}. {description}{' (current)' if mode == current else ''}")
	answer = ask("Mode", str(list(MODES).index(current) + 1))
	return list(MODES)[int(answer) - 1] if answer.isdigit() and 0 < int(answer) <= len(MODES) else current


def ask(question: str, default: str) -> str:
	return input(f"{question} [{default}]: ").strip() or default


def ask_list(question: str, default: tuple[str, ...]) -> tuple[str, ...]:
	return tuple(item.strip() for item in ask(f"{question}, separated by commas", ", ".join(default)).split(",") if item.strip())


def pause_hub() -> None:
	""" Puts the hub's settings aside, keeping them and the tokens for a return to a hub mode. """
	if SETTINGS.exists():
		SETTINGS.replace(PAUSED)
		stp.info(f"Windows app mode: the hub's settings wait in {PAUSED} for a hub mode")


def set_up_server(choices: Choices) -> None:
	""" The hub alone, as on a server: its settings, and whether conversations run here too, on this machine's own accounts. """
	if set_up_hub(choices, server=True):
		guide_accounts(asking=choices.asking)
		stp.info(f"Its runner starts with: {stp.CYAN}uv run clairechan-runner server{stp.RESET}, or deploy/'s units under systemd")
	stp.info(f"This machine serves the hub. Start it with: {stp.CYAN}uv run clairechan-hub serve")


def set_up_hub(choices: Choices, *, server: bool) -> bool:
	""" Writes the hub's settings, from the arguments, the answers, and the settings of before as defaults,
	and says whether this machine runs conversations for it. """
	before = HubSettings.load(SETTINGS if SETTINGS.exists() else PAUSED)
	serving, url = where(choices, before, server=server)
	settings = serving_settings(choices, before, url) if serving else replace(HubSettings(url), wsl=before.wsl)
	settings = hub_choices(choices, settings, server=server, serving=serving)
	question = "Run conversations on this machine too, with its own Claude accounts"
	runs = not server or choices.decide("runner", question, current=RUNNER_TOKEN.exists())

	APP_DATA.mkdir(parents=True, exist_ok=True)
	SETTINGS.write_text(settings.text(), encoding="utf-8")
	PAUSED.unlink(missing_ok=True)
	stp.info(f"Hub settings written to {SETTINGS}")
	if serving:
		pair_this_machine(url, server=server, runs=runs)
	else:
		take_token(url, asking=choices.asking)
	return runs


def where(choices: Choices, before: HubSettings, *, server: bool) -> tuple[bool, str]:
	""" Whether this machine serves the hub, and where its devices reach it. A hub served here goes on being served under
	a new URL on the same host, and a URL on another host without `--listen` means the hub now runs there. """
	arguments, asking = choices.arguments, choices.asking
	url = str(arguments.url or before.url).rstrip("/")
	host = urlsplit(url).hostname
	serving = server or bool(arguments.listen) or (bool(before.listen) and host == urlsplit(before.url).hostname)
	if asking and not server:
		answer = ask("Does this machine serve the hub (y), or reach one on another machine (n)?", "y" if serving else "n")
		serving = answer.lower().startswith("y")
	if asking:
		url = ask("Where devices reach the hub, its https:// URL with its port", url or f"https://{socket.gethostname()}:8443")
	elif not url:
		choices.parser.error("--url is required: where devices reach the hub, such as https://claire.example.org:8443")
	elif before.listen and not serving:
		stp.info(f"The hub now runs on {host}: this machine no longer serves it, unless --listen says where it listens here")
	return serving, url.rstrip("/")


def serving_settings(choices: Choices, before: HubSettings, url: str) -> HubSettings:
	arguments = choices.arguments
	listen = tuple(arguments.listen or before.listen or addresses())
	networks = tuple(arguments.network or before.networks or guessed_networks(listen))
	tls: Path = arguments.tls or before.tls
	if choices.asking:
		stp.info("Reaching the hub is up to you: a VPN, a name that points to this machine, a certificate for that name.")
		listen = ask_list("Addresses it listens on", listen)
		networks = ask_list("Networks it answers, never the whole Internet", networks)
		tls = Path(ask("Folder of its certificate, fullchain.pem and privkey.pem", str(tls))).expanduser()
	networks = checked_networks(choices, networks, accepted=before.networks)
	if not (tls / "fullchain.pem").exists():
		stp.warning(f"No certificate in {tls} yet: the hub starts once fullchain.pem and privkey.pem are there")
	return replace(before, url=url, listen=listen, networks=networks, tls=tls)


def hub_choices(choices: Choices, settings: HubSettings, *, server: bool, serving: bool) -> HubSettings:
	""" The machines and the voice of the hub: WSL beside the app, her voice on the phone where the hub runs,
	and the branch a server follows, the app keeping its own in her config. """
	if not server:
		question = "Run conversations in WSL too, through a runner the app starts beside itself"
		settings = replace(settings, wsl=choices.decide("wsl", question, current=settings.wsl))
	if serving:
		question = "Say her replies in Japanese on the phone, through an AivisSpeech Engine on this machine (see the README)"
		settings = replace(settings, voice=choices.decide("phone_voice", question, current=settings.voice))
	if server:
		settings = replace(settings, update_branch=choices.branch(settings.update_branch))
	return settings


def guessed_networks(listen: tuple[str, ...]) -> tuple[str, ...]:
	""" The /24 of each private address the hub listens on: a public one's may hold other customers of its host.

	>>> guessed_networks(("10.8.0.1", "203.0.113.7", "100.100.1.2"))
	('10.8.0.0/24', '100.100.1.0/24')
	"""
	networks = [ipaddress.ip_network(f"{host}/24", strict=False) for host in listen if ":" not in host]
	return tuple(str(network) for network in networks if private(network))


def private(network: ipaddress.IPv4Network | ipaddress.IPv6Network) -> bool:
	""" Whether a network lies in one of `PRIVATE_NETWORKS`.

	>>> private(ipaddress.ip_network("192.168.1.0/24")), private(ipaddress.ip_network("fd12::/64"))
	(True, True)
	>>> private(ipaddress.ip_network("203.0.113.0/24")), private(ipaddress.ip_network("10.0.0.0/7", strict=False))
	(False, False)
	"""
	if isinstance(network, ipaddress.IPv4Network):
		return any(isinstance(space, ipaddress.IPv4Network) and network.subnet_of(space) for space in PRIVATE_NETWORKS)
	return any(isinstance(space, ipaddress.IPv6Network) and network.subnet_of(space) for space in PRIVATE_NETWORKS)


def checked_networks(choices: Choices, networks: tuple[str, ...], *, accepted: tuple[str, ...] = ()) -> tuple[str, ...]:
	""" The networks the hub answers, once valid: never the whole Internet, and a public one only once the user confirmed it,
	by answering or with `--allow-public-network`, unless the settings of before already had it. """
	for text in networks:
		try:
			network = ipaddress.ip_network(text, strict=False)
		except ValueError:
			choices.parser.error(f"{text} is not a network, such as 10.8.0.0/24")
		if network.prefixlen == 0:
			choices.parser.error(f"{text} is the whole Internet: give the networks of the VPN or of the home")
		if private(network) or text in accepted or choices.arguments.allow_public_network:
			continue
		question = f"{text} is not a private network: other machines of the Internet may be on it. Answer them anyway (y/n)?"
		if not (choices.asking and ask(question, "n").lower().startswith("y")):
			choices.parser.error(f"{text} is not a private network: give --allow-public-network to answer it anyway")
	return networks


def addresses() -> list[str]:
	""" This machine's own IPv4 addresses on its networks, the loopback left out. """
	found = {info[4][0] for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
	return sorted(str(address) for address in found if not ipaddress.ip_address(address).is_loopback)


def pair_this_machine(url: str, *, server: bool, runs: bool) -> None:
	""" Gives this machine its runner token when it runs conversations, removing it otherwise, and on a PC the terminal's,
	written to files of mode 600 and never shown, and pairs again a token issued for another hub or another device. """
	from clairechan.hub.cli import DATABASE
	from clairechan.hub.store import Store
	paired = [("server", "runner", RUNNER_TOKEN)] if runs else []
	if not server:
		paired = [("pc", "runner", RUNNER_TOKEN), ("pc-terminal", "terminal", TERMINAL_TOKEN)]

	store = Store(DATABASE)
	for name, role, path in paired:
		if issued_for(path) != (url, name):
			keep_token(path, store.pair(name, role), url=url, name=name)
			stp.info(f"Paired {name} as {role}: its token is in {path}")
	store.db.close()
	if not runs:
		forget_token(RUNNER_TOKEN)

	if not server:
		stp.info("Her app serves the hub from its next start")
	stp.info(f"For the phone: {stp.CYAN}uv run clairechan-hub pair phone --qr{stp.RESET}, then scan the code")


def take_token(url: str, *, asking: bool) -> None:
	""" The PC's runner token, from the machine that serves the hub at `url`.
	A token issued for another hub or device is dropped, while one without a record, written by hand, is taken as this hub's. """
	issued = issued_for(RUNNER_TOKEN)
	if issued == (url, "pc"):
		return
	if issued is None and RUNNER_TOKEN.exists():
		keep_token(RUNNER_TOKEN, RUNNER_TOKEN.read_text(encoding="utf-8"), url=url, name="pc")
		return

	if issued is not None:
		forget_token(RUNNER_TOKEN)
		stp.warning(f"The runner token was issued for {issued[0]} as {issued[1]}: it is removed")

	command = "clairechan-hub pair pc --role runner"
	if not asking:
		stp.warning(f"No runner token: run {command} on the hub's machine and write what it prints to {RUNNER_TOKEN}")
		return
	token = getpass.getpass(f"Run {command} on the hub's machine, and paste what it prints (hidden, Enter to skip): ").strip()
	if token:
		keep_token(RUNNER_TOKEN, token, url=url, name="pc")


def record_of(token: Path) -> Path:
	""" The file beside a token that records which hub and device it was issued for. """
	return token.with_name(f"{token.name}.toml")


def issued_for(token: Path) -> tuple[str, str] | None:
	""" The hub URL and the device name a token was issued for, None without a token or without its record. """
	if not (token.exists() and record_of(token).exists()):
		return None
	record = tomllib.loads(record_of(token).read_text(encoding="utf-8"))
	return str(record.get("url", "")), str(record.get("name", ""))


def keep_token(token: Path, secret: str, *, url: str, name: str) -> None:
	write_secret(token, secret)
	write_secret(record_of(token), f"url = {json.dumps(url)}\nname = {json.dumps(name)}\n")


def forget_token(token: Path) -> None:
	token.unlink(missing_ok=True)
	record_of(token).unlink(missing_ok=True)


def write_secret(path: Path, secret: str) -> None:
	""" Writes `secret` to a new file, readable by this user alone on Linux and macOS from its creation on.
	Windows ignores the mode, `APP_DATA` being in the user's own profile. """
	path.unlink(missing_ok=True)
	with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w", encoding="utf-8") as file:
		file.write(secret)


def set_up_app(choices: Choices) -> None:
	""" The Windows app's choices, then what it downloads and Claude Code's sign-in. """
	current = Config.load()
	remote = choices.decide(
		"remote_control", "Run each conversation as a claude --remote-control session, which claude.ai and the Claude app list "
		"(n for a plan without Remote Control)", current=current.remote_control,
	)
	set_switch("remote_control", remote, current.remote_control, "Remote control mode")
	allow_claude_desktop(choices)
	question = "Say her replies aloud on this PC, in Japanese, translated by Claude Haiku and said by AivisSpeech"
	set_switch("voice", choices.decide("voice", question, current=current.voice), current.voice, "Her voice")
	question = f'Listen for the wake phrase "Hey {current.name}" (y), or only for the push to talk keys her tray menu records (n)'
	wake = choices.decide("wake_phrase", question, current=current.wake_phrase)
	set_switch("wake_phrase", wake, current.wake_phrase, "The wake phrase")
	follow_branch(choices)
	if not remote:
		guide_accounts(asking=choices.asking)
	prepare_voice()
	prepare_claude()


def set_switch(key: str, value: bool, current: bool, label: str) -> None:
	if value != current:
		save_setting(key, "true" if value else "false", config.USER_CONFIG)
		stp.info(f"{label}: {'on' if value else 'off'}")


def allow_claude_desktop(choices: Choices) -> None:
	""" Lets her fill and send the prompt of a Claude Desktop conversation, the only way in, as Desktop has no API nor sync.
	She still asks before each send, as for any button that sends. """
	apps = dict(Config.load().apps)
	question = "Let her write in the Claude Desktop app's conversations, by its window"
	acting = apps.get(CLAUDE_DESKTOP) == "act"
	allowed = choices.decide("claude_desktop", question, current=acting)
	if allowed == acting:
		return
	if allowed:
		apps[CLAUDE_DESKTOP] = "act"
	else:
		apps.pop(CLAUDE_DESKTOP, None)
	table = ", ".join(f"{json.dumps(program)} = {json.dumps(level)}" for program, level in apps.items())
	save_setting("apps", f"{{ {table} }}", config.USER_CONFIG)
	stp.info(f"Claude Desktop: she {'may' if allowed else 'may no longer'} write in its conversations")


def follow_branch(choices: Choices) -> None:
	""" Has the app update itself from a git branch of this repository, off by default. A machine that only serves the hub
	keeps its branch in the hub's settings. """
	current = Config.load().update_branch
	chosen = choices.branch(current)
	if chosen == current:
		return
	save_setting("update_branch", json.dumps(chosen), config.USER_CONFIG)
	stp.info(f"Updates: she follows {chosen}" if chosen else "Updates: she no longer updates herself")


def guide_accounts(*, asking: bool) -> None:
	""" Adds the accounts a conversation goes to once another nears its limits:
	Claude ones, each signed in from a folder of its own, or an OpenAI-compatible API, which Codex runs. """
	if not asking:
		return
	names = ", ".join(f"{account.name} ({account.engine})" for account in Pool.load(accounts.FILE).accounts)
	stp.info(f"Her accounts: {names}. A new conversation goes to another one once an account nears its limits.")
	question = "Add an account: claude, openai for an OpenAI-compatible API, or no"
	while (kind := ask(question, "no").lower()) in ("claude", "openai"):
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
	name = ask("Its name", "pro")
	folder = Path(ask("The folder Claude Code keeps its login in", f"~/.claude-{name}")).expanduser()
	folder.mkdir(parents=True, exist_ok=True)
	if shutil.which("claude"):
		stp.progress(f"Claude Code opens its sign-in page: sign in with the account {name}.")
		subprocess.run(["claude", "auth", "login"], env=os.environ | {"CLAUDE_CONFIG_DIR": str(folder)}, check=False)
	else:
		stp.warning(f'Install Claude Code, then sign in with CLAUDE_CONFIG_DIR="{folder}" claude auth login')
	token = "" if sys.platform == "win32" else ask("File of its claude setup-token login, which lasts on a server (empty: none)", "")
	return account_entry(name=name, config=folder.as_posix(), token_file=token)


def openai_account() -> str:
	""" An OpenAI-compatible API, run by Codex from a folder of its own whose config names the API. Its key stays in the
	environment variable the user sets, never in a file. """
	if not shutil.which("codex"):
		stp.warning(f"Codex runs these accounts: install its CLI first, {CODEX_CLI}")
	name = ask("Its name", "openai")
	base_url = ask("The API's base URL, which must offer the Responses API, as Codex speaks no other", "https://api.openai.com/v1")
	model = ask("The model it answers with", "")
	if not model:
		stp.warning("No model: no account added")
		return ""

	key = ask("The environment variable you set with its API key, never written here", f"{re.sub(r'\W', '_', name).upper()}_API_KEY")
	folder = Path(ask("Codex's folder for it, its CODEX_HOME", f"~/.codex-{name}")).expanduser()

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


def prepare_voice() -> None:
	import numpy as np

	from clairechan.voice.audio import GPU, RATE, load_whisper
	from clairechan.voice.engines.aivisspeech import MODEL, RUN, install_engine
	from clairechan.voice.wake import load_spotter

	device = "GPU" if GPU else "CPU, as no NVIDIA GPU was found"
	stp.progress(f"Downloading Whisper ({'1.6' if GPU else '0.5'} GB the first time) and running it once on the {device}...")
	segments, _ = load_whisper().transcribe(np.zeros(RATE, np.float32), language="en")
	list(segments)
	stp.progress("Downloading the wake phrase spotter (18 MB the first time)...")
	load_spotter()
	stp.info(f"Whisper runs on the {device}")
	config = Config.load()
	if config.voice and config.voice_engine in ("", "aivisspeech") and not (RUN.exists() and MODEL.exists()):
		stp.progress("Downloading AivisSpeech, her Japanese voice (0.5 GB), which voice = false in the config turns off...")
		install_engine()


def prepare_claude() -> None:
	if not shutil.which("claude"):
		stp.warning(f"Install Claude Code, then run this setup again: {stp.CYAN}https://code.claude.com/docs/en/setup")
		return
	if not signed_in():
		stp.progress("Claude Code opens its sign-in page: sign in with your Claude Pro or Max account.")
		subprocess.run(["claude", "auth", "login"], check=False)
	# The decision stays with the user: Claude Code shows its own dialog, and records the answer in a file it keeps rewriting
	if not trust.is_trusted(HOME):
		stp.progress('Claude Code opens in her folder and asks if you trust it: pick "Yes, I trust this folder", then type /exit')
		HOME.mkdir(parents=True, exist_ok=True)
		subprocess.run(["claude"], cwd=HOME, check=False)

	if signed_in() and trust.is_trusted(HOME):
		stp.info(f"Claude Code is ready. Start the app with: {stp.CYAN}uv run clairechan")
	else:
		stp.warning("Claude Code is not signed in or does not trust this folder yet: run this setup again.")


def signed_in() -> bool:
	""" Whether Claude Code is signed in with a Claude subscription, which the app needs instead of an API key. """
	status = json.loads(subprocess.run(["claude", "auth", "status"], capture_output=True, text=True, check=False).stdout)
	return status.get("authMethod") == "claude.ai"

