""" The voices and the audio devices the tray lists. """
# Imports
import json
import logging
import urllib.request

from stouputils.typing import JsonDict

from clairechan.voice.japanese import API

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
STYLES_TIMEOUT_S: float = 2.0
""" How long AivisSpeech may take to list its voices, which it does only while it runs. """


# Functions
def voice_styles(api: str = API) -> list[tuple[int, str]]:
	""" The styles AivisSpeech offers, each with its voice's name, or none while it is not running. """
	try:
		with urllib.request.urlopen(f"{api}/speakers", timeout=STYLES_TIMEOUT_S) as response:
			speakers: list[JsonDict] = json.loads(response.read())
	except (OSError, ValueError) as error:
		LOG.info("AivisSpeech lists no voices: %s", error)
		return []
	return [(int(style["id"]), f"{speaker['name']} ({style['name']})") for speaker in speakers for style in speaker["styles"]]


def device_names(*, speakers: bool) -> list[str]:
	""" The names Windows gives its speakers, or its microphones, as the meeting transcription matches them. """
	import soundcard as sc

	try:
		return [device.name for device in (sc.all_speakers() if speakers else sc.all_microphones())]
	except Exception as error:
		LOG.warning("No sound devices listed: %s", error)
		return []


def chosen_devices(parts: tuple[str, ...], names: tuple[str, ...]) -> set[int]:
	""" The devices among `names` that one of `parts`, as the config names them, matches, ignoring case.

	>>> sorted(chosen_devices(("rode",), ("Headset", "Microphone (RODE NT-USB)", "RODE Wireless")))
	[1, 2]
	"""
	return {index for index, name in enumerate(names) if any(part.lower() in name.lower() for part in parts)}


def device_parts(parts: tuple[str, ...], names: tuple[str, ...], chosen: tuple[int, ...]) -> tuple[str, ...]:
	""" The `parts` of device names to write once the devices at `chosen` are checked.

	A part that names no device listed now is kept, as for a device unplugged for the day. Another part stays while a device
	it matches stays checked. A device newly checked is named in full.

	>>> device_parts(("RODE", "Dock"), ("Headset", "Microphone (RODE)"), (0,))
	('Dock', 'Headset')
	>>> device_parts(("RODE",), ("Headset", "Microphone (RODE)"), (0, 1))
	('RODE', 'Headset')
	"""
	kept = [part for part in parts if not chosen_devices((part,), names) or chosen_devices((part,), names) & set(chosen)]
	named = [names[index] for index in chosen if not chosen_devices(tuple(kept), (names[index],))]
	return (*kept, *named)

