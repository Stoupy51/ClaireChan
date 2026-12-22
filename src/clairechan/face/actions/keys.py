""" Keys she presses for the user: ShadowPlay's clip and the PC's mute. """
# Imports
from clairechan.face.actions.base import Action, Group, press
from clairechan.i18n import tr

# Constants
VK_MENU, VK_F10 = 0x12, 0x79
VK_MUTE = 0xAD
GROUP: Group = Group("keys", "ShadowPlay clip and mute", remote=True)
ACTIONS: list[Action] = [
	Action(
		name="clip",
		description="Saves the last minutes of the game with ShadowPlay, by pressing Alt+F10.",
		phrases=r"(?:enregistre|clippe|clip|save)(?: (?:ça|ca|ce moment|les dernières minutes|that|it|the replay))?",
		run=lambda _: press(VK_MENU, VK_F10, said=tr("I pressed Alt+F10 for ShadowPlay.", "J'ai appuyé sur Alt+F10 pour ShadowPlay.")),
	),
	Action(
		name="mute",
		description="Mutes the PC's sound, or unmutes it when it is muted.",
		phrases=r"coupe le son|(?:re)?mets le son|mute|unmute",
		run=lambda _: press(VK_MUTE, said=tr("Done.", "C'est fait.")),
	),
]

