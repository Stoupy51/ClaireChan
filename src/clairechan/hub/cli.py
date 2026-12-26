""" `clairechan-hub`: serves the hub, and pairs or revokes the devices that may reach it. """
# Imports
import argparse
import asyncio
import ctypes
import logging
import os
import socket
import subprocess
import threading
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING, NoReturn

from clairechan import updater
from clairechan.hub.store import EXPIRING, ROLES, Device, Store
from clairechan.hub_protocol.settings import SETTINGS, HubSettings
from clairechan.paths import APP_DATA, ROOT

if TYPE_CHECKING:
	from clairechan.hub.server import Hub
	from clairechan.hub.voice import Speaker

# Constants
DATABASE: Path = APP_DATA / "hub.db"
SERVICE: str = "clairechan-hub"
""" The systemd user unit of `deploy/`, which the hub restarts once its code is updated. """
RUNNER_SERVICE: str = "clairechan-runner"
""" The unit of the server's runner, which runs the same folder: restarted too when it runs, so that it runs the new code. """
RUNNER: str = "server"
""" The machine that runner connects to the hub as. """
DAY_S: int = 86400
HUB_SYNC: tuple[str, ...] = ("uv", "sync", "--no-default-groups", "--group", "hub")
""" The dependencies a hub installs: those of the hub group only. """
SYNCHRONIZE: int = 0x00100000
""" The right to wait for a Windows process to end. """
INFINITE: int = 0xFFFFFFFF


# Functions
def main() -> None:
	parser = argparse.ArgumentParser(prog="clairechan-hub", description=__doc__)
	parser.add_argument("--db", type=Path, default=DATABASE)
	commands = parser.add_subparsers(dest="command", required=True)
	serve = commands.add_parser("serve", help="Serves the hub over TLS.")
	serve.add_argument("--host", action="append", help=f"An address to listen on, those of {SETTINGS} when none is given.")
	serve.add_argument("--port", type=int, help="The port of the URL of the settings when not given.")
	serve.add_argument("--tls", type=Path, help="Folder of fullchain.pem and privkey.pem.")
	serve.add_argument("--while-running", type=int, metavar="PID", help="Stops once this Windows process ends, as her app's hub does.")
	pair = commands.add_parser(
		"pair", help="Prints the token of a new device, shown only this once, revoking the one its name had in that role.",
	)
	pair.add_argument(
		"name", help="For a runner, the machine it runs on: pc or server. For a terminal, that machine followed by -terminal, "
		"such as pc-terminal, the only machine whose sessions its hooks may post.",
	)
	pair.add_argument("--role", choices=ROLES, default="client")
	pair.add_argument("--qr", action="store_true", help="Shows a QR code that opens the PWA with the token, for a phone.")
	commands.add_parser("devices", help="Lists the devices.")
	revoke = commands.add_parser("revoke", help="Revokes a device's token, by its id as devices lists it.")
	revoke.add_argument("id", type=int)
	arguments = parser.parse_args()

	arguments.db.parent.mkdir(parents=True, exist_ok=True)
	settings = HubSettings.load()
	store = Store(arguments.db, settings.client_token_days * DAY_S)
	with closing(store.db):
		match arguments.command:
			case "serve":
				hosts = arguments.host or list(settings.listen)
				if not hosts or not settings.networks:
					raise SystemExit(f"No address to listen on or no network to answer in {SETTINGS}: run clairechan-setup --mode hub")
				if arguments.while_running:
					threading.Thread(target=exit_after, args=(arguments.while_running,), daemon=True).start()
				serve_hub(store, settings, hosts, arguments.port or settings.port, arguments.tls or settings.tls)
			case "pair" if arguments.qr:
				show_qr(f"{settings.url}/#token={store.pair(arguments.name, arguments.role)}")
			case "pair":
				print(store.pair(arguments.name, arguments.role))
			case "devices":
				for device, revoked in store.devices():
					print(f"{device.id}\t{device.role}\t{device.name}\t{state_of(store, device, revoked=revoked)}")
			case _:
				print("Revoked." if store.revoke(arguments.id) else "No such device.")


def state_of(store: Store, device: Device, *, revoked: bool) -> str:
	""" Whether a device's token works, and until when for one that expires. """
	if revoked:
		return "(revoked)"
	if store.expired(device):
		return "(expired)"
	if store.lifetime and device.role == EXPIRING:
		return f"until {time.strftime('%Y-%m-%d %H:%M', time.localtime(device.issued + store.lifetime))}, renewed when used"
	return ""


def show_qr(link: str) -> None:
	""" Prints a QR code of the link: the phone's camera opens it, and the page keeps the token found after its #. """
	import qrcode

	code = qrcode.QRCode(border=2)
	code.add_data(link)
	code.print_ascii(invert=True)
	print("Scan it with the phone, on a network the hub answers. The token is shown only this once.")


def serve_hub(store: Store, settings: HubSettings, hosts: list[str], port: int, tls: Path) -> None:
	""" Runs the hub until it is stopped, on each address that exists now, without an access log,
	which would write the tokens of browsers' WebSockets. While a change keeps its code from loading,
	it only follows its branch, so that the fix still reaches it. """
	import uvicorn

	try:
		from clairechan.hub.calls import Phone
		from clairechan.hub.calls.hearing import Detector
		from clairechan.hub.calls.mouth import Mouth
		from clairechan.hub.clients import MESSAGE_BYTES
		from clairechan.hub.ears import Ears
		from clairechan.hub.push import Pusher
		from clairechan.hub.server import create_app
		from clairechan.voice.correction import Corrector

		ears = Ears(Corrector(env) if (env := claude_environment()) else None)
		notifier = Pusher(settings.contact or settings.url)
		mouth = Mouth()
		phone = Phone(env, mouth, Detector) if env else None
		app = create_app(store, settings.networks, ears, notifier=notifier, speaker=speaker_of(settings), phone=phone)
	except Exception:
		if not settings.update_branch:
			raise
		logging.getLogger("clairechan.hub").exception("The hub does not start: following %s for a fix", settings.update_branch)
		follow_branch(settings.update_branch, verify=settings.update_verify_signatures, working=lambda: False)

	threading.Thread(target=ears.load, daemon=True).start()
	if phone:
		threading.Thread(target=mouth.fetch, daemon=True).start()

	if settings.update_branch:
		hub: Hub = app.state.hub
		following = {
			"verify": settings.update_verify_signatures,
			"working": lambda: asyncio.run_coroutine_threadsafe(hub.working(RUNNER), hub.loop).result(),
		}
		threading.Thread(target=follow_branch, args=(settings.update_branch,), kwargs=following, daemon=True).start()
	sockets = [listening for host in hosts if (listening := bound(host, port))]
	if not sockets:
		raise SystemExit(f"None of {', '.join(hosts)} exists on this machine")
	config = uvicorn.Config(
		app, ssl_certfile=tls / "fullchain.pem", ssl_keyfile=tls / "privkey.pem",
		access_log=False, log_level="warning", ws_ping_interval=20, ws_max_size=MESSAGE_BYTES,
	)
	uvicorn.Server(config).run(sockets=sockets)


def exit_after(pid: int) -> None:
	""" Ends the hub once the process of `pid` has ended, at once when it is already gone. """
	kernel32 = ctypes.windll.kernel32
	inherit_handle = False
	kernel32.WaitForSingleObject(kernel32.OpenProcess(SYNCHRONIZE, inherit_handle, pid), INFINITE)
	os._exit(0)


def follow_branch(branch: str, *, verify: bool, working: Callable[[], bool]) -> NoReturn:
	""" Pulls the branch every `updater.CHECK_S` seconds, signed commits only with `verify`,
	and restarts the hub's service when it brought new commits, which ends this process.
	Both wait while `working` says that the restart would cut a conversation. """
	updated = False
	while True:
		time.sleep(updater.CHECK_S)
		if working():
			continue
		updated = updated or updater.update(ROOT, branch, HUB_SYNC, verify=verify)
		if updated and not working():
			updated = False
			logging.getLogger("clairechan.hub").warning("Updated from %s, restarting %s", branch, SERVICE)
			subprocess.run(["systemctl", "--user", "try-restart", RUNNER_SERVICE], check=False)
			subprocess.run(["systemctl", "--user", "restart", SERVICE], check=False)


def speaker_of(settings: HubSettings) -> Speaker | None:
	""" Her voice when `hub.toml` turns it on, translating on the first Claude account of `accounts.toml`. """
	if not settings.voice:
		return None
	from clairechan.hub.voice import HubVoice
	from clairechan.voice.japanese import Engine, Translator

	if (env := claude_environment()) is None:
		logging.getLogger("clairechan.hub").warning("No voice: no Claude account in accounts.toml to translate with")
		return None
	return HubVoice(Engine(settings.voice_engine), settings.voice_style, Translator(env))


def claude_environment() -> dict[str, str] | None:
	""" The environment of `claude` on the first Claude account of `accounts.toml`, None without one. """
	from clairechan.claude_code import environment
	from clairechan.conversations.accounts import Pool

	account = next((account for account in Pool.load().accounts if account.engine == "claude"), None)
	return environment(account.config, account.token) if account else None


def bound(host: str, port: int) -> socket.socket | None:
	""" A socket bound to the address, of its family.
	None when the machine does not have it, such as the VPN's while OpenVPN is down. """
	listening = socket.socket(socket.AF_INET6 if ":" in host else socket.AF_INET, socket.SOCK_STREAM)
	listening.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
	try:
		listening.bind((host, port))
	except OSError as error:
		logging.getLogger("clairechan.hub").warning("Not listening on %s: %s", host, error)
		listening.close()
		return None
	return listening


if __name__ == "__main__":
	main()

