""" The test Minecraft clients of tools/minecraft, game instances of their own, each driven through the HTTP bridge its mod opens.

On close, the JVM exits on a native crash (0xC0000005) after "Stopping!", which does no harm to a test client.
"""
# Imports
import json
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

from stouputils.typing import JsonDict

from clairechan import hidden_desktop
from clairechan.config import Config
from clairechan.face.actions.report import Answer, Picture
from clairechan.i18n import tr
from clairechan.paths import APP_DATA, ROOT

# Constants
CLIENTS: int = 3
""" How many test clients may run at once, as many as the client runs of build.gradle. """
BRIDGE_PORT: int = 47620
""" Client n's bridge listens on BRIDGE_PORT + n, the `clairechan.bridge.port` its run of build.gradle sets. """
CLIENT: Path = ROOT / "tools" / "minecraft"
""" The Gradle project of the bridge mod, whose runClient tasks start the test clients. """
MODS: tuple[str, ...] = (
	"sodium-*.jar",
	"iris-*.jar",
	"continuity-*.jar",
	"entityculling-*.jar",
	"ImmediatelyFast-*.jar",
	"lithium-*.jar",
	"ferritecore-*.jar",
	"skinlayers3d-*.jar",
)
""" The mods of the user's install that the test clients load, each by the glob of its jar: the libraries they need are inside. """
OVERRIDES: dict[str, str] = {
	"overrideWidth": "1280",
	"overrideHeight": "720",
	"soundCategory_master": "0.0",
	"chatLinksPrompt": "false",
	"realmsNotifications": "false",
	"maxFps": "30",
	"enableVsync": "false",
}
""" What a test client changes in the user's options: a 1280x720 window, no sound, no prompt about links or Realms, and 30 frames
a second, enough for a game nobody watches: a recording lifts that limit while it runs. """
LEASES: Path = APP_DATA / "minecraft"
""" One file per client being started, so that two sessions starting at once get different clients. """
LOADING_S: int = 180
""" How long a lease holds a client that does not answer yet: past it, its start is taken as failed. """


# Functions
def start(folder: str, pack: str, settings: Config) -> str:
	""" Starts the first free test client at idle priority on a hidden desktop, with the install's options, mods and packs.

	`pack` is the resource pack file to load, and the one `settings` gives the project folder `folder` when empty.
	"""
	install = Path(settings.minecraft_install)
	if not settings.minecraft_install or not install.is_dir():
		return tr(
			"Set minecraft_install in config.toml to your Minecraft folder, whose options and mods the test clients copy.",
			"Renseigne minecraft_install (config.toml) avec ton dossier Minecraft : options et mods en sont copiés.",
		)
	pack = pack or settings.minecraft_packs.get(Path(folder).name, "")
	if pack and not (install / "resourcepacks" / pack).exists():
		return tr(
			f"No resource pack {pack} in {install / 'resourcepacks'}.",
			f"Aucun pack {pack} dans {install / 'resourcepacks'}.",
		)

	client = next((n for n in range(1, CLIENTS + 1) if not taken(n)), None)
	if client is None:
		return tr(f"All {CLIENTS} test clients are in use.", f"Les {CLIENTS} clients de test sont pris.")

	LEASES.mkdir(parents=True, exist_ok=True)
	(LEASES / f"client{client}").touch()
	game = CLIENT / ("run" if client == 1 else f"run{client}")
	prepare(game, install, pack)
	hidden_desktop.run(command("runClient" if client == 1 else f"runClient{client}"), str(game))
	return tr(
		f"Test client {client} is starting: pass client {client} to the other minecraft tools. "
		"Ready once its state says loading: false.",
		f"Le client de test {client} démarre : passe client {client} aux autres outils minecraft. "
		"Prêt quand son état dit loading: false.",
	)


def command(task: str) -> str:
	""" What starts a client: the command Gradle wrote for its `task`, or Gradle itself, which writes it again,
	when the mod or its build changed since. """
	written = CLIENT / "build" / "commands" / f"{task}.json"
	sources = [CLIENT / "build.gradle", CLIENT / "gradle.properties", *(CLIENT / "src").rglob("*")]
	if written.exists() and written.stat().st_mtime > max(source.stat().st_mtime for source in sources):
		return subprocess.list2cmdline(json.loads(written.read_text(encoding="utf-8")))
	# A daemon started from the user's desktop would open the game there, outside the idle job.
	return f'"{CLIENT}\\gradlew.bat" -p "{CLIENT}" writeCommands {task} --no-daemon --console=plain'


def prepare(game: Path, install: Path, pack: str) -> None:
	""" Refreshes the game folder of a test client from the install, so its options, mods and packs match it at each start. """
	shutil.rmtree(game / "mods", ignore_errors=True)
	(game / "mods").mkdir(parents=True)
	jars = [*(CLIENT / "mods").glob("*.jar"), *(jar for glob in MODS for jar in (install / "mods").glob(glob))]
	for jar in jars:
		shutil.copy2(jar, game / "mods" / jar.name)

	shutil.copytree(install / "config", game / "config", dirs_exist_ok=True)
	shutil.copy2(install / "servers.dat", game / "servers.dat")
	(game / "resourcepacks").mkdir(exist_ok=True)
	if pack:
		shutil.copy2(install / "resourcepacks" / pack, game / "resourcepacks" / pack)
	write_options(install / "options.txt", game / "options.txt", pack)


def write_options(source: Path, target: Path, pack: str) -> None:
	""" Copies the install's options with the test overrides, and loads `pack` in place of any other file pack. """
	settings = dict(line.split(":", 1) for line in source.read_text(encoding="utf-8").splitlines() if ":" in line)
	packs: list[str] = [name for name in json.loads(settings["resourcePacks"]) if not name.startswith("file/")]
	file_packs = [f"file/{pack}"] if pack else []
	settings |= OVERRIDES
	settings["resourcePacks"] = json.dumps([*packs, *file_packs], separators=(",", ":"))
	target.write_text("".join(f"{key}:{value}\n" for key, value in settings.items()), encoding="utf-8")


def taken(client: int) -> bool:
	lease = LEASES / f"client{client}"
	starting = lease.exists() and time.time() - lease.stat().st_mtime < LOADING_S
	return starting or call(client, "/state").startswith("{")


def screenshot(client: int) -> Answer:
	""" What the test client shows, which the bridge saves into a picture file. """
	answer = call(client, "/screenshot")
	path = json.loads(answer).get("path") if answer.startswith("{") else None
	return Picture(said=answer, path=Path(path)) if path else answer


def call(client: int, route: str, body: JsonDict | None = None) -> str:
	""" The bridge's JSON answer to a route, or why the client cannot answer. """
	url = f"http://127.0.0.1:{BRIDGE_PORT + client}{route}"
	request = urllib.request.Request(url, data=json.dumps(body or {}).encode(), method="POST")
	try:
		with urllib.request.urlopen(request, timeout=15) as response:
			return response.read().decode()
	except (urllib.error.URLError, TimeoutError):
		return tr(
			f"Test client {client} is not running: start one with minecraft_start.",
			f"Le client de test {client} ne tourne pas : lance-en un avec minecraft_start.",
		)

