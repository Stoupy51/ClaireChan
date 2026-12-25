""" How the app quits: after compacting a large conversation, so that the next start does not reread it all once its prompt
cache expired. """
# Imports
from typing import TYPE_CHECKING

from PySide6.QtCore import QCoreApplication, QTimer

from clairechan.link import PEER, to_face
from clairechan.voice.meeting import MEETING

if TYPE_CHECKING:
	from clairechan.app.core import Core

# Constants
COMPACT_TIMEOUT_MS: int = 180_000
""" How long quitting waits for the session's compaction. """


# Functions
def quit_from_menu(core: Core) -> None:
	""" The user's quit, which also ends the transcription and the running turns.
	A restart or another instance goes on with them. """
	MEETING.stop()
	for conversation in core.registry.conversations:
		core.cut.answered(conversation)
	shut_down(core)


def shut_down(core: Core) -> None:
	""" Quits once the conversation her voice talks to compacted, when it is large enough to be worth it. """
	session = core.sessions.get(core.registry.focused)
	if not session or session.busy or not session.compact():
		PEER.send(to_face.Quitting(compacting_s=0))
		QCoreApplication.quit()
		return
	PEER.send(to_face.Quitting(compacting_s=COMPACT_TIMEOUT_MS // 1000))
	session.compacted.connect(QCoreApplication.quit)
	QTimer.singleShot(COMPACT_TIMEOUT_MS, QCoreApplication.quit)

