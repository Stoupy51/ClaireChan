""" `hub.toml` in `APP_DATA`, which `clairechan-setup` writes: where this machine reaches the hub,
and on the machine that serves it, where it listens and whom it answers. """
# Imports
import json
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Self, cast
from urllib.parse import urlsplit

from clairechan.config import APP_DATA

# Constants
SETTINGS: Path = APP_DATA / "hub.toml"
TLS: Path = Path.home() / ".local" / "share" / "clairechan" / "tls"
TOKEN_DAYS: int = 30
""" How many days a phone's token lasts unless the PWA renews it, which it does each day it is opened. """


# Classes
@dataclass(frozen=True)
class HubSettings:
	url: str = ""
	""" Where the devices of this machine reach the hub, such as https://claire.example.org:8443, empty without a hub. """
	listen: tuple[str, ...] = ()
	""" The addresses the hub listens on, set only on the machine that serves it. """
	networks: tuple[str, ...] = ()
	""" The networks a request may come from: those of the VPN or of the home, never the whole Internet. """
	tls: Path = TLS
	""" The folder of the certificate, fullchain.pem and privkey.pem. """
	wsl: bool = False
	""" Whether the PC app starts the hub's `wsl` runner in WSL beside itself. """
	update_branch: str = ""
	""" The git branch the hub's folder follows to update itself and restart its service, empty to follow none. """
	update_verify_signatures: bool = True
	""" Whether an update applies only commits whose signature git verifies, with the keys this machine trusts. """
	client_token_days: int = TOKEN_DAYS
	""" How many days a client's token lasts after it was issued or last renewed, 0 for ever. """
	voice: bool = False
	""" Whether the hub says her replies in Japanese to the phones that want them, translated by Haiku and synthesized
	by the AivisSpeech Engine of `voice_engine`. Without it, or while that engine does not answer, phones use their own voice. """
	voice_engine: str = "http://127.0.0.1:10101"
	voice_style: int = 0
	""" The engine's style her voice speaks in, as its `/speakers` lists them, 0 for the first one it offers. """
	contact: str = ""
	""" A mailto: address push services may write to about the hub's notifications, the hub's URL without its port when empty. """

	@classmethod
	def load(cls, path: Path = SETTINGS) -> Self:
		""" The settings of the file, the defaults when it does not exist.

		>>> HubSettings.load(Path("missing.toml")).url
		''
		>>> import tempfile
		>>> with tempfile.TemporaryDirectory() as folder:
		... 	_ = (Path(folder) / "hub.toml").write_text('voice = true\\nvoice_style = 888753760')
		... 	loaded = HubSettings.load(Path(folder) / "hub.toml")
		>>> loaded.voice, loaded.voice_engine, loaded.voice_style
		(True, 'http://127.0.0.1:10101', 888753760)
		"""
		if not path.exists():
			return cls()
		values = tomllib.loads(path.read_text(encoding="utf-8"))
		return cls(
			url=str(values.get("url", "")).rstrip("/"),
			listen=tuple(cast(list[str], values.get("listen", []))),
			networks=tuple(cast(list[str], values.get("networks", []))),
			tls=Path(str(values["tls"])).expanduser() if "tls" in values else TLS,
			wsl=bool(values.get("wsl", False)),
			update_branch=str(values.get("update_branch", "")).strip(),
			update_verify_signatures=bool(values.get("update_verify_signatures", True)),
			client_token_days=max(int(values.get("client_token_days", TOKEN_DAYS)), 0),
			voice=bool(values.get("voice", False)),
			voice_engine=str(values.get("voice_engine", cls.voice_engine)),
			voice_style=int(values.get("voice_style", 0)),
			contact=str(values.get("contact", "")).strip(),
		)

	@property
	def port(self) -> int:
		""" The port of the URL, which the hub listens on.

		>>> HubSettings("https://claire.example.org:8443").port, HubSettings("https://claire.example.org").port
		(8443, 443)
		"""
		return urlsplit(self.url).port or 443

	@property
	def runners(self) -> str:
		""" The WebSocket of the runners.

		>>> HubSettings("https://claire.example.org:8443").runners
		'wss://claire.example.org:8443/ws/runner'
		"""
		return f"wss://{urlsplit(self.url).netloc}/ws/runner"

	def text(self) -> str:
		""" The file's text for these settings, as setup writes it.

		>>> print(HubSettings("https://h:8443", ("10.0.0.1",), ("10.0.0.0/24",), Path("/tls")).text())
		# Where this machine reaches Claire's hub. Written by clairechan-setup, which you may run again.
		url = "https://h:8443"
		# Only where the hub runs: the addresses it listens on, the networks it answers, its certificate's folder.
		listen = ["10.0.0.1"]
		networks = ["10.0.0.0/24"]
		tls = "/tls"
		# Days a phone's token lasts unless the PWA renews it, which it does each day it is opened, 0 for ever.
		client_token_days = 30
		<BLANKLINE>
		>>> HubSettings("https://h:8443", ("10.0.0.1",), update_branch="main").text().splitlines()[-1]
		'update_verify_signatures = true'
		"""
		lines = [
			"# Where this machine reaches Claire's hub. Written by clairechan-setup, which you may run again.",
			f"url = {quoted(self.url)}",
		]
		if self.listen:
			lines += [
				"# Only where the hub runs: the addresses it listens on, the networks it answers, its certificate's folder.",
				f"listen = [{', '.join(quoted(host) for host in self.listen)}]",
				f"networks = [{', '.join(quoted(network) for network in self.networks)}]",
				f"tls = {quoted(self.tls.as_posix())}",
				"# Days a phone's token lasts unless the PWA renews it, which it does each day it is opened, 0 for ever.",
				f"client_token_days = {self.client_token_days}",
			]
			if self.contact:
				lines += ["# Who push services may write to about the hub's notifications.", f'contact = "{self.contact}"']
			if self.update_branch:
				lines += [
					"# The branch of this folder's git repository to follow: every minute the hub pulls it and restarts its service.",
					f"update_branch = {quoted(self.update_branch)}",
					"# Whether an update applies only commits whose signature git verifies with this machine's keys.",
					f"update_verify_signatures = {str(self.update_verify_signatures).lower()}",
				]
		if self.wsl:
			lines += ["# The PC app starts a runner in WSL beside itself.", "wsl = true"]
		if self.voice:
			lines += [
				"# Her Japanese voice for the phones, by the AivisSpeech Engine at voice_engine (its style 0 being its first one).",
				"voice = true",
				f"voice_engine = {quoted(self.voice_engine)}",
				f"voice_style = {self.voice_style}",
			]
		return "\n".join(lines) + "\n"


# Functions
def quoted(value: str) -> str:
	r""" A TOML basic string of the value, whose escapes JSON's are.

	>>> print(quoted('C:\\it\'s "here"'))
	"C:\\it's \"here\""
	"""
	return json.dumps(value)

