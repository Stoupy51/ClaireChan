""" What her face applies of the config when its file changes, and what she says about it. """
# Imports
import logging
from dataclasses import fields

from PySide6.QtCore import QFileSystemWatcher

from clairechan.config import USER_CONFIG, Config
from clairechan.face import avatar as avatar_module, sounds
from clairechan.face.assistant import Assistant
from clairechan.i18n import tr
from clairechan.modules import skins
from clairechan.voice import mixer

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
CONFIG_NOTICE_MS: int = 6000
""" How long she stays up to say what she applied from the saved config. """
SESSION_KEYS: frozenset[str] = frozenset(
	{"agent_model", "effort", "advisor", "prompt", "commit_changes", "rtk", "name", "intro", "tone"},
)
""" Settings Claude Code reads only when it starts, applied by restarting the session on the same conversation. """


# Functions
def reload(watcher: QFileSystemWatcher, assistant: Assistant) -> None:
	""" Applies the saved config to what her face holds of it. The core gives it to her ears and her voice. """
	# Editors save by replacing the file, which drops it from the watch
	watcher.addPath(str(USER_CONFIG))
	try:
		config = Config.load()
	# Whatever the user wrote there: a broken table, a regex that does not compile, a word where a number goes
	except Exception as error:  # noqa: BLE001
		tell_error(assistant, f"{type(error).__name__}: {error}")
		return
	changed = [field.name for field in fields(Config) if getattr(config, field.name) != getattr(assistant.config, field.name)]
	if changed:
		apply(assistant, config, changed)


def apply(assistant: Assistant, config: Config, changed: list[str]) -> None:
	""" Has her face and her asker use `config`, whose `changed` settings she tells unless her menu changed them. """
	LOG.info("Config changed: %s", ", ".join(changed))
	assistant.config = assistant.permissions.config = config
	assistant.avatar.bubble.typing_speed = config.typing_speed
	if "avatar_zoom" in changed or "text_zoom" in changed:
		assistant.avatar.set_zoom(config.avatar_zoom, config.text_zoom)
		assistant.pill.set_zoom(config.avatar_zoom)
	if "name" in changed:
		assistant.avatar.bubble.name = config.name
	if "skin" in changed:
		assistant.avatar.set_skin(config.skin)
	if not {"name", "skin"}.isdisjoint(changed):
		mixer.name_session(config.name, skins.icon_file(skins.load(config.skin)))
	if "sounds" in changed:
		sounds.use(config.sounds)
		avatar_module.chime("done")
	if "bubble_width" in changed or "bubble_height" in changed:
		assistant.avatar.set_bubble_size(config.bubble_width, config.bubble_height)

	if "fps" in changed:
		assistant.avatar.set_fps(config.fps)
		assistant.pill.set_fps(config.fps)

	if "model" in changed:
		assistant.switch_model(config.model)
	restarting = not SESSION_KEYS.isdisjoint(changed)
	assistant.turn.restart_pending = assistant.turn.restart_pending or restarting
	told = [name for name in changed if name not in assistant.quiet]
	assistant.quiet.difference_update(changed)
	later = tr(
		" I'll restart the Claude session to apply it once I have nothing running.",
		" Je relance la session Claude pour l'appliquer dès que je n'ai plus rien en cours.",
	) if assistant.turn.restart_pending else ""
	if told:
		names = ", ".join(told)
		assistant.appear("happy", bubble=tr(f"I reread your config: {names}.", f"J'ai relu ta config : {names}.") + later)
	elif restarting:
		assistant.appear("happy", bubble=later.strip())
	else:
		return
	assistant.presence.stay(CONFIG_NOTICE_MS)


def tell_error(assistant: Assistant, error: str) -> None:
	LOG.warning("Config not applied: %s", error)
	assistant.appear("sad", bubble=tr(
		f"I can't read your config, I'm keeping the settings I have: {error}",
		f"Je n'arrive pas à lire ta config, je garde les réglages que j'ai : {error}",
	))
	assistant.presence.stay(CONFIG_NOTICE_MS)

