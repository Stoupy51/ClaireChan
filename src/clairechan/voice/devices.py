""" The sound devices Windows lists, which the tray offers and the meeting transcription records,
named without loading what hears them: soundcard is imported only when they are listed. """
# Imports
import logging

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")


# Functions
def device_names(*, speakers: bool) -> list[str]:
	""" The names Windows gives its speakers, or its microphones, which `audio.sound_device` matches,
	none when Windows cannot list them. """
	import soundcard as sc

	try:
		return [device.name for device in (sc.all_speakers() if speakers else sc.all_microphones())]
	except RuntimeError as error:
		# What soundcard raises for an error of Windows' audio service
		LOG.warning("No sound devices listed: %s", error)
		return []

