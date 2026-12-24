""" The PC's ears, which the hub lends a finished dictation: their Whisper keeps to one language, which Parakeet does not. """
# Imports
import asyncio
import base64
import uuid
from typing import TYPE_CHECKING

from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub.server import Hub

# Constants
ANSWER_S: float = 12.0
""" How long the PC has to write it, well under the 20 s a phone waits for the last words of a dictation. """


# Functions
async def written(hub: Hub, sound: bytes) -> str:
	""" The words of the sound as the PC writes them, empty while it is away or too slow. """
	request = uuid.uuid4().hex
	answer = hub.asked[request] = asyncio.get_running_loop().create_future()
	asked = to_runner.Transcribe(request=request, sound=base64.b64encode(sound).decode())
	try:
		if not await hub.send_runner("pc", asked):
			return ""
		told = await asyncio.wait_for(answer, ANSWER_S)
	except TimeoutError:
		return ""
	finally:
		del hub.asked[request]
	return told.text if isinstance(told, to_hub.Transcribed) else ""

