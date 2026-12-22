""" Whether she is up, shrunk to the pill or gone, and how long what she shows stays. """
# Imports
from PySide6.QtCore import QObject, QPoint, QTimer

from clairechan.face import markdown
from clairechan.face.avatar import Avatar
from clairechan.face.avatar.pill import Pill

# Constants
HEARD_MS: int = 4000
""" How long the sentence she understood stays up when the session does not start on it right away. """
SPOKEN_MS: int = 1500
""" How long she stays once her voice has said a line. """


# Classes
class Presence(QObject):
	""" Her avatar and her pill: which one shows, for how long, and when she gives way. """

	def __init__(self, avatar: Avatar, pill: Pill) -> None:
		super().__init__()
		self.avatar = avatar
		self.pill = pill
		self.dismiss = QTimer(self)
		self.dismiss.setSingleShot(True)
		self.listening = False
		""" Whether the push to talk keys are down: she stays on screen until their release, whatever the session does meanwhile. """
		self.dreaming = False
		""" Whether the dream runs: she gives way to her pill rather than leave. """

	def stay(self, ms: int) -> None:
		""" Keeps what she shows up for `ms` milliseconds, then `dismiss` times out. """
		self.dismiss.start(ms)

	def extend(self, spoken_s: float) -> None:
		""" Keeps her up until her voice has said a line that lasts `spoken_s`, if she was going to leave before. """
		if self.showing:
			self.dismiss.start(max(self.dismiss.remainingTime(), round(1000 * spoken_s) + SPOKEN_MS))

	@property
	def showing(self) -> bool:
		""" Whether what she shows is still within the time `stay` gave it. """
		return self.dismiss.isActive()

	def covered(self, agents: set[str]) -> bool:
		""" Whether the bubble holds something she was asked for, which the tool calls and texts of the `agents` must not replace. """
		return bool(agents) and self.showing

	def shrink_unless_showing(self) -> None:
		""" Gives way to the pill, but not while the bubble holds something she was asked for, or while she listens. """
		if not self.showing and not self.listening:
			self.shrink()

	def shrink(self) -> None:
		self.avatar.pop_out()
		self.pill.show_at(self.avatar.home() + QPoint(self.avatar.width(), self.avatar.height()))

	def away(self) -> None:
		if self.dreaming:
			self.shrink()
			return
		self.pill.hide()
		self.avatar.pop_out()

	def set_dreaming(self, *, dreaming: bool) -> None:
		self.dreaming = dreaming
		self.pill.set_dreaming(dreaming=dreaming)

	def on_open_requests(self, count: int) -> None:
		""" Requests stay open: her pill counts them, and shows when she has nothing else up. """
		self.pill.set_waiting(count)
		if count:
			self.shrink_unless_showing()


# Functions
def reading_ms(text: str) -> int:
	""" How long a text stays up: 4 s, plus 50 ms per character, which the bubble scrolls through at that pace, 60 s at most. """
	return min(4000 + 50 * len(markdown.plain(text)), 60_000)

