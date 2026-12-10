""" The transcription of a meeting, which the core runs beside her ears. """
# Imports
from clairechan.face.actions.base import Action, Group, ask_core
from clairechan.link import to_core

# Constants
GROUP: Group = Group("meeting", "Meeting transcription")
ACTIONS: list[Action] = [
	Action(
		name="meeting_start",
		description="Writes what the PC plays and the microphone hears into a file of the Transcriptions folder, until meeting_stop.",
		phrases=r"(?:lance|démarre|commence) (?:la |une )?(?:re)?transcription(?: de la réunion)?|transcris(?: la réunion)?"
		r"|(?:start )?(?:transcribing|transcribe)(?: the meeting)?|start (?:a |the )?transcription",
		run=lambda _: ask_core(to_core.Meeting(on=True)),
		threaded=True,
	),
	Action(
		name="meeting_stop",
		description="Stops the transcription started by meeting_start and says where its file is.",
		phrases=r"(?:arrête|stoppe|termine|coupe) (?:la )?(?:re)?transcription|stop (?:the )?(?:transcription|transcribing)",
		run=lambda _: ask_core(to_core.Meeting(on=False)),
		threaded=True,
	),
]

