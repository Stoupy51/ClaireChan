""" Where the hub runs, and how this machine pairs with it. """
# Imports
import getpass
import ipaddress
import json
import os
import socket
import tomllib
from pathlib import Path
from urllib.parse import urlsplit

import stouputils as stp
from msgspec.structs import replace

from clairechan import setup
from clairechan.hub_protocol.settings import SETTINGS, HubSettings
from clairechan.paths import APP_DATA
from clairechan.setup import accounts

# Constants
PAUSED: Path = APP_DATA / "hub.off.toml"
""" Where the Windows app mode puts the hub's settings aside, read again as defaults when a hub mode comes back. """
RUNNER_TOKEN: Path = APP_DATA / "runner.token"
TERMINAL_TOKEN: Path = APP_DATA / "terminal.token"
PRIVATE_NETWORKS: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = tuple(
	ipaddress.ip_network(network) for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "100.64.0.0/10", "fc00::/7")
)
""" The networks no host of the Internet is on: RFC 1918's, the shared space of CGNAT and VPNs such as Tailscale, IPv6's ULA. """


# Functions
def pause_hub() -> None:
	""" Puts the hub's settings aside, keeping them and the tokens for a return to a hub mode. """
	if SETTINGS.exists():
		SETTINGS.replace(PAUSED)
		stp.info(f"Windows app mode: the hub's settings wait in {PAUSED} for a hub mode")


def set_up_server(choices: setup.Choices) -> None:
	""" The hub alone, as on a server: its settings, and whether conversations run here too, on this machine's own accounts. """
	if set_up_hub(choices, server=True):
		accounts.guide_accounts(asking=choices.asking)
		stp.info(f"Its runner starts with: {stp.CYAN}uv run clairechan-runner server{stp.RESET}, or deploy/'s units under systemd")
	stp.info(f"This machine serves the hub. Start it with: {stp.CYAN}uv run clairechan-hub serve")


def set_up_hub(choices: setup.Choices, *, server: bool) -> bool:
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


def where(choices: setup.Choices, before: HubSettings, *, server: bool) -> tuple[bool, str]:
	""" Whether this machine serves the hub, and where its devices reach it. A hub served here goes on being served under
	a new URL on the same host, and a URL on another host without `--listen` means the hub now runs there. """
	arguments, asking = choices.arguments, choices.asking
	url = str(arguments.url or before.url).rstrip("/")
	host = urlsplit(url).hostname
	serving = server or bool(arguments.listen) or (bool(before.listen) and host == urlsplit(before.url).hostname)
	if asking and not server:
		answer = setup.ask("Does this machine serve the hub (y), or reach one on another machine (n)?", "y" if serving else "n")
		serving = answer.lower().startswith("y")
	if asking:
		url = setup.ask("Where devices reach the hub, its https:// URL with its port", url or f"https://{socket.gethostname()}:8443")
	elif not url:
		choices.parser.error("--url is required: where devices reach the hub, such as https://claire.example.org:8443")
	elif before.listen and not serving:
		stp.info(f"The hub now runs on {host}: this machine no longer serves it, unless --listen says where it listens here")
	return serving, url.rstrip("/")


def serving_settings(choices: setup.Choices, before: HubSettings, url: str) -> HubSettings:
	arguments = choices.arguments
	listen = tuple(arguments.listen or before.listen or addresses())
	networks = tuple(arguments.network or before.networks or guessed_networks(listen))
	tls: Path = arguments.tls or before.tls
	if choices.asking:
		stp.info("Reaching the hub is up to you: a VPN, a name that points to this machine, a certificate for that name.")
		listen = setup.ask_list("Addresses it listens on", listen)
		networks = setup.ask_list("Networks it answers, never the whole Internet", networks)
		tls = Path(setup.ask("Folder of its certificate, fullchain.pem and privkey.pem", str(tls))).expanduser()
	networks = checked_networks(choices, networks, accepted=before.networks)
	if not (tls / "fullchain.pem").exists():
		stp.warning(f"No certificate in {tls} yet: the hub starts once fullchain.pem and privkey.pem are there")
	return replace(before, url=url, listen=listen, networks=networks, tls=tls)


def hub_choices(choices: setup.Choices, settings: HubSettings, *, server: bool, serving: bool) -> HubSettings:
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


def checked_networks(choices: setup.Choices, networks: tuple[str, ...], *, accepted: tuple[str, ...] = ()) -> tuple[str, ...]:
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
		if not (choices.asking and setup.ask(question, "n").lower().startswith("y")):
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

