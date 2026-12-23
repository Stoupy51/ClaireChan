""" The hub's finished dictations, which the PC's Whisper writes as it writes what is said to the PC: in one language
from start to end, where the hub's Parakeet may change language halfway. """
# Imports
import asyncio
import base64
import logging
from typing import TYPE_CHECKING

import numpy as np

from clairechan.hub_protocol import to_hub, to_runner

if TYPE_CHECKING:
	from clairechan.hub_protocol.connection import Socket
	from clairechan.voice.listener import Listener

# Constants
LOG: logging.Logger = logging.getLogger("clairechan")
WRITING: set[asyncio.Task[None]] = set()
""" The dictations being written, kept until done. """


# Functions
def write_soon(message: to_runner.Transcribe, listener: Listener, socket: Socket) -> None:
	""" Writes it on a task of its own, so that it holds back nothing the hub asks meanwhile. """
	writing = asyncio.create_task(write(message, listener, socket))
	WRITING.add(writing)
	writing.add_done_callback(WRITING.discard)


async def write(message: to_runner.Transcribe, listener: Listener, socket: Socket) -> None:
	# Imported at run time, its audio libraries set COM's thread mode before `voice.mixer` can, and the app fails to start
	from clairechan.voice.audio import load_whisper

	sound = np.frombuffer(base64.b64decode(message.sound), np.int16).astype(np.float32) / 32768.0
	whisper = await asyncio.to_thread(load_whisper)
	text, _language, _probability = await asyncio.wrap_future(listener.transcribing(whisper, sound))

	LOG.info("Wrote a dictation of the hub, %d characters", len(text))
	await socket.send(to_hub.ENCODER.encode(to_runner.Transcribed(request=message.request, text=text)).decode())

