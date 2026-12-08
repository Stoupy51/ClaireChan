""" `hub.toml` in `APP_DATA`, which `clairechan-setup` writes: where this machine reaches the hub,
and on the machine that serves it, where it listens and whom it answers. """
# Imports
import json
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Self
from urllib.parse import urlsplit

from stouputils.typing import JsonDict, is_generic_instance

from clairechan.config import APP_DATA

# Constants
SETTINGS: Path = APP_DATA / "hub.toml"
TLS: Path = Path.home() / ".local" / "share" / "clairechan" / "tls"
TOKEN_DAYS: int = 30
""" How many days a phone's token lasts unless the PWA renews it, which it does each day it is opened. """
COPIES_DAYS: int = 30
""" How many days the copy of an idle conversation is kept, as long as Claude Code keeps its own transcripts by default. """
COPIES_GB: float = 10.0
TAKEOVER_MINUTES: float = 10.0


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
	own_remotes: tuple[str, ...] = ()
	""" Patterns of the remotes of the user's own repositories: a conversation working in a git repository is copied
	to the other machine only when one of its remotes matches one, whatever its remotes when there are none. """
	never_copied: tuple[str, ...] = ()
	""" Folders whose conversations never leave the machine that holds them, with the folders within. """
	private_tools: tuple[str, ...] = ()
	""" Patterns that keep a conversation off the other machine once its transcript holds one, its copy there being deleted:
	the tools of a client's tracker, for instance. """
	copies_days: int = COPIES_DAYS
	""" Days the copy of a conversation that does nothing more is kept. """
	copies_gb: float = COPIES_GB
	""" The most the copies take together, those of the conversations idle the longest deleted beyond. """
	takeover_minutes: float = TAKEOVER_MINUTES
	""" Minutes a machine stays away while prompts wait for it before the hub suggests resuming its conversation on another one. """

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
			listen=strings(values, "listen", path),
			networks=strings(values, "networks", path),
			tls=Path(str(values["tls"])).expanduser() if "tls" in values else TLS,
			wsl=bool(values.get("wsl", False)),
			update_branch=str(values.get("update_branch", "")).strip(),
			update_verify_signatures=bool(values.get("update_verify_signatures", True)),
			client_token_days=max(int(values.get("client_token_days", TOKEN_DAYS)), 0),
			voice=bool(values.get("voice", False)),
			voice_engine=str(values.get("voice_engine", cls.voice_engine)),
			voice_style=int(values.get("voice_style", 0)),
			contact=str(values.get("contact", "")).strip(),
			own_remotes=strings(values, "own_remotes", path),
			never_copied=strings(values, "never_copied", path),
			private_tools=strings(values, "private_tools", path),
			copies_days=max(int(values.get("copies_days", COPIES_DAYS)), 1),
			copies_gb=max(float(values.get("copies_gb", COPIES_GB)), 0.1),
			takeover_minutes=max(float(values.get("takeover_minutes", TAKEOVER_MINUTES)), 1.0),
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
		lines += self.copy_lines()
		if self.voice:
			lines += [
				"# Her Japanese voice for the phones, by the AivisSpeech Engine at voice_engine (its style 0 being its first one).",
				"voice = true",
				f"voice_engine = {quoted(self.voice_engine)}",
				f"voice_style = {self.voice_style}",
			]
		return "\n".join(lines) + "\n"

	def copy_lines(self) -> list[str]:
		r""" The lines of the settings of the conversations' copies that differ from their defaults.

		>>> HubSettings(own_remotes=("github\\.com[:/]me/",), copies_days=7).copy_lines()[2:]
		['own_remotes = ["github\\\\.com[:/]me/"]', 'copies_days = 7']
		"""
		lines: list[str] = []
		lists = (("own_remotes", self.own_remotes), ("never_copied", self.never_copied), ("private_tools", self.private_tools))
		if any(items for _key, items in lists):
			lines += [
				"# The conversations copied to the other machine: only those in your own repositories, never in these folders,",
				"# nor those whose transcript holds one of these patterns, such as a client's tools.",
				*(f"{key} = [{', '.join(quoted(item) for item in items)}]" for key, items in lists if items),
			]
		lines += [f"copies_days = {self.copies_days}"] if self.copies_days != COPIES_DAYS else []
		lines += [f"copies_gb = {self.copies_gb}"] if self.copies_gb != COPIES_GB else []
		lines += [f"takeover_minutes = {self.takeover_minutes}"] if self.takeover_minutes != TAKEOVER_MINUTES else []
		return lines


# Functions
def quoted(value: str) -> str:
	r""" A TOML basic string of the value, whose escapes JSON's are.

	>>> print(quoted('C:\\it\'s "here"'))
	"C:\\it's \"here\""
	"""
	return json.dumps(value)


def strings(values: JsonDict, key: str, path: Path) -> tuple[str, ...]:
	""" The list of strings under the key, empty when it is not there.

	Raises:
		ValueError: The key holds something else, such as one address where a list is expected.
	"""
	found = values.get(key, [])
	if not is_generic_instance(found, list[str]):
		raise ValueError(f"{key} in {path} must be a list of strings, not {found!r}")
	return tuple(found)

