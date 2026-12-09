""" What her face tells when the hub and the PC speak other versions of their protocol. """
# Imports
from clairechan.face.assistant import Assistant, reading_ms
from clairechan.i18n import tr


# Functions
def tell_hub_outdated(assistant: Assistant) -> None:
	""" Says that the phone cannot reach her until whichever of the hub and the PC is behind is updated. """
	said = tr(
		"My hub and I speak other versions of our protocol, so my phone cannot reach me. "
		"Update the one that is behind: the hub or this PC.",
		"Mon hub et moi ne parlons pas la même version, mon téléphone ne peut plus me joindre. "
		"Mets à jour celui qui est en retard : le hub ou ce PC.",
	)
	assistant.appear("sad", bubble=said)
	assistant.dismiss.start(reading_ms(said))
	assistant.say_aloud(said)

