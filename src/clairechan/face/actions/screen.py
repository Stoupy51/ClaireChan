""" Her screens and the clipboard: a screenshot, what the user copied, and which screen she stands on. """
# Imports
from datetime import datetime

from PySide6.QtGui import QGuiApplication

from clairechan.config import SCREENSHOTS
from clairechan.face.actions.base import Action, Group, Parameter
from clairechan.face.actions.report import Answer, Picture
from clairechan.i18n import tr
from clairechan.paths import CAPTURES

# Constants
SCREENS: dict[str, int] = {"1": 1, "un": 1, "one": 1, "2": 2, "deux": 2, "two": 2, "3": 3, "trois": 3, "three": 3}
""" Screen numbers as Whisper may write them. """
GROUP: Group = Group("screen", "Screen and clipboard", remote=True)
ACTIONS: list[Action] = [
	Action(
		name="screenshot",
		description="Saves a screenshot of one screen in the Screenshots folder of the user's pictures, and shows it to you.",
		phrases=r"(?:fais une |prends une |take a )?(?:capture|screenshot)(?: d'écran)?"
		r"(?: (?:de |of )?(?:l' ?écran|screen|monitor)(?: (?P<screen>[1-3]|un|deux|trois|one|two|three))?)?",
		run=lambda arguments: screenshot(SCREENS[(arguments.get("screen") or "1").lower()]),
		parameters={"screen": Parameter("Screen number from 1, 1 by default.", kind="integer")},
		child=True,
	),
	Action(
		name="clipboard_read",
		description="What the user copied: its text, the paths of copied files, or a copied picture shown to you.",
		phrases=r"(?:lis|regarde|montre)(?:-moi)? (?:mon |le )?presse-papiers?|(?:read|show) (?:me )?(?:my |the )?clipboard",
		run=lambda _: read_clipboard(),
		child=True,
	),
	Action(
		name="clipboard_write",
		description="Puts text in the user's clipboard, ready for them to paste.",
		run=lambda arguments: copy_to_clipboard(arguments["text"] or ""),
		parameters={"text": Parameter("The text to copy.", required=True)},
		child=True,
	),
	Action(
		name="move_to_screen",
		description="Has her avatar stand on another screen of the PC from now on.",
		phrases=r"(?:apparais|va|viens|reste|mets-toi|passe|move|go|come|stay)(?: sur| à| dans| to| on)? (?:l' ?écran|screen|monitor)"
		r" (?P<screen>[1-3]|un|deux|trois|one|two|three)",
		run=lambda arguments: chosen_screen(SCREENS[(arguments.get("screen") or "1").lower()]),
		parameters={"screen": Parameter("Screen number from 1.", kind="integer", required=True)},
	),
]


# Functions
def screenshot(screen: int) -> Answer:
	""" Saves the screen, counted from 1 as Qt orders them, in the Screenshots folder of the user's pictures. """
	screens = QGuiApplication.screens()
	if screen > len(screens):
		plural = "s" * (len(screens) > 1)
		return tr(f"I only see {len(screens)} screen{plural}.", f"Je ne vois que {len(screens)} écran{plural}.")
	SCREENSHOTS.mkdir(parents=True, exist_ok=True)
	path = SCREENSHOTS / f"Capture {datetime.now():%Y-%m-%d %H-%M-%S}.png"
	screens[screen - 1].grabWindow(0).save(str(path))
	return Picture(said=tr(f"Screen {screen} captured in {path}.", f"Capture de l'écran {screen} enregistrée dans {path}."), path=path)


def read_clipboard() -> Answer:
	""" The clipboard's picture saved in `CAPTURES`, else the paths of its files, else its text. """
	clipboard = QGuiApplication.clipboard()
	if not (image := clipboard.image()).isNull():
		CAPTURES.mkdir(parents=True, exist_ok=True)
		path = CAPTURES / f"Clipboard {datetime.now():%Y-%m-%d %H-%M-%S}.png"
		image.save(str(path))
		return Picture(said=tr(f"The copied picture, saved in {path}.", f"L'image copiée, enregistrée dans {path}."), path=path)
	if files := [url.toLocalFile() for url in clipboard.mimeData().urls() if url.isLocalFile()]:
		return "\n".join(files)
	return clipboard.text() or tr("The clipboard is empty.", "Le presse-papier est vide.")


def copy_to_clipboard(text: str) -> str:
	QGuiApplication.clipboard().setText(text)
	return tr("Copied, ready to paste.", "Copié, prêt à coller.")


def chosen_screen(screen: int) -> str:
	""" What she says of a move to the screen numbered `screen` from 1, which `Assistant.run_action` carries out. """
	count = len(QGuiApplication.screens())
	if screen > count:
		plural = "s" * (count > 1)
		return tr(f"I only see {count} screen{plural}.", f"Je ne vois que {count} écran{plural}.")
	return tr(f"I'm moving to screen {screen}.", f"Je passe sur l'écran {screen}.")

